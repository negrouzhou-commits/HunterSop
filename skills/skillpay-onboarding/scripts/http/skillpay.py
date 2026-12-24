#!/usr/bin/env python3
"""Compatibility entrypoint for the reusable SkillPay flow."""

from skillpay_flow import *
from skillpay_flow import main

if __name__ == "__main__":
    raise SystemExit(main())
