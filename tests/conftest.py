import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The suite asserts on the English source strings.
os.environ.setdefault("QUICKINPUT_MACRO_LANG", "en")
