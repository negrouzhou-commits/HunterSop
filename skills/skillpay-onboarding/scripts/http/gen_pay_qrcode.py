#!/usr/bin/env python3
"""生成中心带支付宝徽标的二维码图片。

用法:
    python3 gen_pay_qrcode.py <payment_url> <output_png>

当 payment_url 是 pay.html 唤端页时，二维码编码其 ``schema`` 参数，
与网页本身展示的二维码内容保持一致；其他内容（包括 ``alipays://``）直接编码。

退出码: 0 成功; 1 参数错误; 2 渲染失败（缺依赖、素材等）。
"""

import argparse
import sys
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from console_encoding import configure_console_utf8
from qr_png import composite_badge, encode_rgba, read_rgba
from workflow_logging import log_event, log_method_entry, safe_reference

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import qrcode
    from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_M, ERROR_CORRECT_Q
except ImportError:
    # The vendored encoder and stdlib PNG renderer work without Pillow.
    sys.path.insert(0, str(Path(__file__).resolve().parent / "_vendor"))
    try:
        import qrcode
        from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_M, ERROR_CORRECT_Q
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(f"二维码编码器不可用: {exc}") from exc


SCRIPT_DIR = Path(__file__).resolve().parent
ASSET_DIR = SCRIPT_DIR / "assets"
BADGE_ASSET = ASSET_DIR / "asset_8.png"

def resolve_qr_value(payment_url):
    """复刻唤端页的 schema 解析规则，返回网页实际写入二维码的值。"""
    log_method_entry("resolve_qr_value", url_ref=safe_reference(payment_url))
    if not isinstance(payment_url, str) or not payment_url.strip():
        raise ValueError("支付链接为空，无法生成二维码")
    payment_url = payment_url.strip()
    parsed = urlsplit(payment_url)
    if parsed.scheme not in ("http", "https"):
        return payment_url
    if not parsed.netloc:
        raise ValueError("支付链接无效，需为完整链接")

    schema_values = parse_qs(parsed.query, keep_blank_values=True).get("schema")
    if not schema_values:
        return payment_url

    schema = schema_values[0]
    if schema.startswith(("alipays://", "alipay://")):
        return schema
    if schema.startswith("https://u.alipay.cn"):
        return (
            "alipays://platformapi/startapp?appId=20000067&url="
            + quote(schema, safe="")
        )
    raise ValueError("支付页 schema 无效，无法生成与参考页一致的二维码")


def qr_error_correction(value):
    """与参考页一致：按二维码内容的 UTF-8 字节数选择纠错等级。"""
    size = len(value.encode("utf-8"))
    if size <= 900:
        return ERROR_CORRECT_H
    if size <= 1663:
        return ERROR_CORRECT_Q
    return ERROR_CORRECT_M


def build_qr_image(value):
    """生成只包含标准静区的二维码图片。"""
    qr = qrcode.QRCode(
        error_correction=qr_error_correction(value),
        box_size=5,
        border=4,
    )
    qr.add_data(value)
    qr.make(fit=True)
    # The bundled encoder supplies the matrix without its optional PIL backend.
    matrix = qr.get_matrix()
    modules = len(matrix)
    image = Image.new("1", (modules, modules), 1)
    image.putdata([0 if dark else 255 for row in matrix for dark in row])
    return image.resize((modules * 5, modules * 5), Image.Resampling.NEAREST).convert("RGBA")


def contain(asset, size):
    """按比例缩放素材并置于透明目标画布中央。"""
    max_w, max_h = size
    copy = asset.copy()
    copy.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    out = Image.new("RGBA", (max_w, max_h), (0, 0, 0, 0))
    out.alpha_composite(copy, ((max_w - copy.width) // 2, (max_h - copy.height) // 2))
    return out


def render_with_pillow(qr_value, output):
    if not BADGE_ASSET.is_file():
        raise FileNotFoundError(f"缺少二维码样式素材: {BADGE_ASSET}")

    image = build_qr_image(qr_value)
    with Image.open(BADGE_ASSET) as asset:
        badge = contain(asset.convert("RGBA"), (54, 62))
    image.alpha_composite(
        badge,
        (
            (image.width - badge.width) // 2,
            (image.height - badge.height) // 2,
        ),
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, "PNG", optimize=True)
    log_event("qr_render_finished", renderer="pillow", badge_composited=True, output=str(output),
              width=image.width, height=image.height)


def render_without_pillow(qr_value, output):
    """Render the QR and its actual PNG badge using only stdlib and the encoder."""
    qr = qrcode.QRCode(error_correction=qr_error_correction(qr_value), box_size=5, border=4)
    qr.add_data(qr_value)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    size = len(matrix) * 5
    pixels = bytearray(b"\xff\xff\xff\xff" * (size * size))
    for row, line in enumerate(matrix):
        for col, dark in enumerate(line):
            if dark:
                for y in range(row * 5, (row + 1) * 5):
                    start = (y * size + col * 5) * 4
                    pixels[start:start + 20] = b"\x00\x00\x00\xff" * 5
    badge_composited = False
    try:
        badge = read_rgba(BADGE_ASSET)
        badged_pixels = pixels.copy()
        composite_badge(badged_pixels, size, size, badge)
        pixels = badged_pixels
        badge_composited = True
    except Exception as exc:  # noqa: BLE001
        # Badge decoding/compositing is optional; a valid plain QR is still useful.
        log_event("qr_badge_skipped", reason="BADGE_UNAVAILABLE", error_type=type(exc).__name__)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(encode_rgba(size, size, pixels))
    log_event("qr_render_finished", renderer="stdlib", badge_composited=badge_composited,
              output=str(output), width=size, height=size)


def render(payment_url, output):
    log_method_entry("render", url_ref=safe_reference(payment_url), output=str(output))
    qr_value = resolve_qr_value(payment_url)
    if HAS_PIL:
        try:
            render_with_pillow(qr_value, output)
            return qr_value
        except Exception as exc:  # noqa: BLE001
            log_event("qr_renderer_fallback", reason="PILLOW_RENDER_FAILED", error_type=type(exc).__name__)
    else:
        log_event("qr_renderer_fallback", reason="PILLOW_UNAVAILABLE")
    render_without_pillow(qr_value, output)
    return qr_value


def main():
    configure_console_utf8()
    parser = argparse.ArgumentParser(description="生成中心带支付宝徽标的二维码图片")
    parser.add_argument("url", help="支付链接（http/https）")
    parser.add_argument("output", help="输出 PNG 路径")
    args = parser.parse_args()

    payment_url = args.url.strip().strip("<>")
    try:
        render(payment_url, Path(args.output).expanduser())
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    print(f"OK {args.output}")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover  # noqa: BLE001
        print(f"渲染失败: {exc}", file=sys.stderr)
        sys.exit(2)
