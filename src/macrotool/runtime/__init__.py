"""Qt-bound coordination between the core logic and the input backends.

These objects live on the GUI thread and speak through Qt signals, but they do
not build or own any windows.
"""
