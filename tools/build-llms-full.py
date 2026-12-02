#!/usr/bin/env python3
"""Rebuild llms-full.txt from README.md and the numbered files, in reading order.
Run from the repository root after changing any markdown file:  python3 tools/build-llms-full.py"""
import glob, os
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(root)
files = ["README.md"] + sorted(glob.glob("[0-9][0-9]-*.md"))
out = ["# Kaspa builder notes for AI agents: all files in reading order\n\n"
       "Generated from the repository's markdown files. The files are the source; regenerate this after any change.\n"]
for f in files:
    with open(f, encoding="utf-8") as fh:
        out.append("\n\n\n<!-- FILE: %s -->\n\n" % f + fh.read())
with open("llms-full.txt", "w", encoding="utf-8") as fh:
    fh.write("".join(out))
print("llms-full.txt: %d files" % len(files))
