"""Voicebank value object for the supplied MIT VSQX writer.

Discovery uses our native engine; importing this module never scans disks,
creates AppData folders or launches an editor.
"""
from dataclasses import dataclass


@dataclass
class Voicebank:
    id: str
    name: str
    display: str
    bs: int = 4
    pc: int = 0
    path: str = ""
    source: str = "native"
