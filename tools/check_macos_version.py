"""Which macOS does the built app need?   python tools/check_macos_version.py "dist/ChurchRadio Studio.app"

Fails if a program or library in it asks for a macOS newer than 14 (MLX: 15, which is used only there).
The app is built on a newer macOS than it must run on, and pip may take packages made for that one.
"""
import os
import struct
import sys

ARM64, BUILD_VERSION, VERSION_MIN = 0x0100000C, 0x32, 0x24


def needs(path):
    """The lowest macOS, as (major, minor), of an arm64 Mach-O file; None for any other file."""
    with open(path, "rb") as f:
        data = f.read()
    start = 0
    if data[:4] == b"\xca\xfe\xba\xbe":  # several processors in one file
        count = struct.unpack(">I", data[4:8])[0]
        parts = [struct.unpack(">5I", data[8 + 20 * i:28 + 20 * i]) for i in range(count)] if count < 10 else []
        start = next((p[2] for p in parts if p[0] == ARM64), None)
    if start is None or data[start:start + 4] != b"\xcf\xfa\xed\xfe":
        return None
    at = start + 32
    for _ in range(struct.unpack("<I", data[start + 16:start + 20])[0]):
        command, size = struct.unpack("<II", data[at:at + 8])
        if command in (BUILD_VERSION, VERSION_MIN):
            version = struct.unpack("<I", data[at + 12:at + 16] if command == BUILD_VERSION else data[at + 8:at + 12])[0]
            return version >> 16, version >> 8 & 255
        at += size
    return None


def main(app):
    checked, bad = 0, []
    for folder, _, names in os.walk(app):
        for name in names:
            path = os.path.join(folder, name)
            version = None if os.path.islink(path) else needs(path)
            if version is None:
                continue
            checked += 1
            inside = os.path.relpath(path, app)
            if version > ((15, 0) if "mlx" in inside.split(os.sep) else (14, 0)):
                bad.append(f"{inside} needs macOS {version[0]}.{version[1]}")
    print("\n".join(bad) or f"{checked} programs and libraries: all run on macOS 14 (MLX: 15).")
    return 1 if bad or not checked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
