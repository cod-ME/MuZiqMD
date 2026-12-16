"""Remove the MethodParameters attributes from compiled .class files.

javac 21 writes a MethodParameters attribute (parameter names for reflection) for every method with a
compiler-made parameter, such as an inner class's constructor or a bridge method, with no name for those
parameters. d8 from the Android SDK's build-tools 34.0.0 can't read a parameter without a name and stops
("Cannot invoke String.length() because <parameter1> is null"). Android has no use for the attribute, so it
is left out before dexing. Only that attribute goes; everything else in the file is copied byte for byte,
so the result is the same every time."""
import struct

DROP = b"MethodParameters"


def _skip_constant_pool(data, pos):
    count = struct.unpack_from(">H", data, pos)[0]
    pos += 2
    utf8 = {}
    i = 1
    while i < count:
        tag = data[pos]
        pos += 1
        if tag == 1:                                  # Utf8
            n = struct.unpack_from(">H", data, pos)[0]
            utf8[i] = data[pos + 2:pos + 2 + n]
            pos += 2 + n
        elif tag in (3, 4):                           # Integer, Float
            pos += 4
        elif tag in (5, 6):                           # Long, Double: two slots
            pos += 8
            i += 1
        elif tag in (7, 8, 16, 19, 20):               # Class, String, MethodType, Module, Package
            pos += 2
        elif tag in (9, 10, 11, 12, 17, 18):          # refs, NameAndType, Dynamic, InvokeDynamic
            pos += 4
        elif tag == 15:                               # MethodHandle
            pos += 3
        else:
            raise ValueError("unknown constant pool tag %d" % tag)
        i += 1
    return pos, utf8


def _attributes(data, pos, utf8, out, drop):
    """Copy an attributes table from data[pos:] to out, leaving out the ones named in drop."""
    count = struct.unpack_from(">H", data, pos)[0]
    pos += 2
    kept = []
    for _ in range(count):
        name, length = struct.unpack_from(">HI", data, pos)
        end = pos + 6 + length
        if utf8.get(name) not in drop:
            kept.append(data[pos:end])
        pos = end
    out += struct.pack(">H", len(kept))
    for a in kept:
        out += a
    return pos, count - len(kept)


def strip(data):
    """data: a .class file. Returns (new bytes, how many attributes were removed)."""
    if data[:4] != b"\xca\xfe\xba\xbe":
        raise ValueError("not a class file")
    pos, utf8 = _skip_constant_pool(data, 8)
    pos += 6                                          # access_flags, this_class, super_class
    n_if = struct.unpack_from(">H", data, pos)[0]
    pos += 2 + 2 * n_if
    out = bytearray(data[:pos])
    removed = 0
    for drop in ((), (DROP,)):                        # fields keep everything; methods lose MethodParameters
        count = struct.unpack_from(">H", data, pos)[0]
        out += data[pos:pos + 2]
        pos += 2
        for _ in range(count):
            out += data[pos:pos + 6]                  # access_flags, name_index, descriptor_index
            pos, n = _attributes(data, pos + 6, utf8, out, set(drop))
            removed += n
    pos, _ = _attributes(data, pos, utf8, out, set())  # the class's own attributes
    if pos != len(data):
        raise ValueError("class file has %d bytes left over" % (len(data) - pos))
    return bytes(out), removed


def strip_file(path):
    with open(path, "rb") as f:
        data = f.read()
    new, removed = strip(data)
    if removed:
        with open(path, "wb") as f:
            f.write(new)
    return removed
