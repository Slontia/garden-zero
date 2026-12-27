#!/usr/bin/env python3
"""Reject syntax and unresolved-name errors; existing style is not a CI blocker."""
import ast
from pathlib import Path
import sys
from pyflakes.checker import Checker
from pyflakes import messages

ROOT = Path(__file__).resolve().parents[2]
ERRORS = (messages.UndefinedName, messages.UndefinedLocal, messages.DuplicateArgument,
          messages.ReturnOutsideFunction, messages.BreakOutsideLoop, messages.ContinueOutsideLoop)
failed = False
for path in sorted((ROOT / 'lib').glob('*.py')):
    try:
        result = Checker(ast.parse(path.read_text(), filename=str(path)), filename=str(path))
        for item in result.messages:
            if isinstance(item, ERRORS): print(item); failed = True
    except SyntaxError as error:
        print(error); failed = True
if not failed: print('Python syntax and name checks passed')
sys.exit(int(failed))
