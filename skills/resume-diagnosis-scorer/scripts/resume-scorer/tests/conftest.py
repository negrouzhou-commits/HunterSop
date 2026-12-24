"""汇总打印断言数，让 check_contract.py 入口沿用「共 N 项断言」的输出。"""


def pytest_terminal_summary(terminalreporter):
    import sys
    mod = sys.modules.get("test_contract") or sys.modules.get("tests.test_contract")
    if mod is not None:
        terminalreporter.write_line(f"共 {mod.CHECKS} 项断言")
