"""
Content of the user blocks of ST25TB (SRIxxx) tags: Violet ztamps and
nano:ztags, Karotz flatnanoz, nano:ztags and bookz.

Both readers (cr14 on /dev/rfid0, st25r391x on /dev/nfc0) read blocks 7-15
and the system block 255, 4 bytes each, least significant byte first.

Block 7 may hold:
- pynab's header: "Nb", picture, app (big endian), app data in blocks 8-15;
- the value Karotz tags were made with: app (16 bits), type (4 bits),
  pict (7 bits), color (5 bits), from the most significant bit. The Karotz
  reads the tag's type and color there (rfid-daemon);
- nothing (FFFFFFFF), on Violet tags.

pynab keeps a Karotz value: it then writes its header in block 8 and its
app data in blocks 9-15 (28 bytes instead of 32). Tags whose block 7 is
locked use the same layout, as long as blocks 8-15 are not locked.
"""

import struct
from enum import IntEnum
from typing import NamedTuple, Optional

from .rfid import TagFlags

NABAZTAG_SIGNATURE = 0x4E62  # b"Nb"
FIRST_USER_BLOCK = 7
LAST_USER_BLOCK = 15
SYSTEM_BLOCK = 255
# Blocks the readers read when a tag is detected.
READ_BLOCKS = [*range(FIRST_USER_BLOCK, LAST_USER_BLOCK + 1), SYSTEM_BLOCK]
BLANK_BLOCK = 0xFFFFFFFF


class KarotzTagType(IntEnum):
    FLAT = 1
    NANOZTAG = 2
    ZTAMPS = 3
    DRESS = 4
    BOOKZ = 5


class KarotzColor(IntEnum):
    NONE = 0
    RED = 1
    BLUE = 2
    GREEN = 3
    YELLOW = 4
    PINK = 5
    BLACK = 6
    GREY = 7
    ORANGE = 8
    PURPLE = 9
    WHITE = 10
    DARK_RED = 11
    DARK_BLUE = 12
    DARK_GREEN = 13
    DARK_YELLOW = 14
    BROWN = 16


class ST25TBContent(NamedTuple):
    """What a tag's blocks 7-15 and 255 hold, for pynab."""

    flags: TagFlags
    # Block of pynab's header: where it was read, or where it will be written.
    header_block: int
    picture: Optional[int] = None
    app: Optional[int] = None
    app_data: Optional[bytes] = None
    # Decoded Karotz block 7, if any.
    karotz: Optional[dict] = None


def has_signature(block: int) -> bool:
    return block >> 16 == NABAZTAG_SIGNATURE


def decode_karotz(block7: int) -> Optional[dict]:
    """
    Decode a Karotz block 7. Returns None when the block holds no Karotz
    value (blank, pynab header, unknown type or color).
    """
    if has_signature(block7):
        return None
    type_value = (block7 >> 12) & 0xF
    color_value = block7 & 0x1F
    if type_value not in {t.value for t in KarotzTagType}:
        return None
    if color_value not in {c.value for c in KarotzColor}:
        return None
    return {
        "app": block7 >> 16,
        "type": KarotzTagType(type_value).name.lower(),
        "pict": (block7 >> 5) & 0x7F,
        "color": KarotzColor(color_value).name.lower(),
    }


def is_block_locked(system_block: int, block: int) -> bool:
    """
    Blocks 7 to 15 are locked (for good: OTP bits) when bit 16 + block of
    the system block is 0 (STMicroelectronics SRI512/SRIX4K datasheets).
    """
    return not (system_block >> (16 + block)) & 1


def decode_blocks(data: bytes) -> ST25TBContent:
    """
    Decode blocks 7-15 and 255 (40 bytes, as read, each block least
    significant byte first).
    """
    blocks = [
        int.from_bytes(data[i * 4 : i * 4 + 4], "little")
        for i in range(len(READ_BLOCKS))
    ]
    block7 = blocks[0]
    system_block = blocks[-1]
    karotz = decode_karotz(block7)
    if has_signature(block7):
        header_block = FIRST_USER_BLOCK
    elif karotz is not None or is_block_locked(system_block, FIRST_USER_BLOCK):
        header_block = FIRST_USER_BLOCK + 1
    else:
        header_block = FIRST_USER_BLOCK
    flags = TagFlags(0)
    for block in range(header_block, LAST_USER_BLOCK + 1):
        if is_block_locked(system_block, block):
            flags |= TagFlags.READONLY
            break
    header_index = header_block - FIRST_USER_BLOCK
    header = blocks[header_index]
    if has_signature(header):
        return ST25TBContent(
            flags=flags | TagFlags.FORMATTED,
            header_block=header_block,
            picture=(header >> 8) & 0xFF,
            app=header & 0xFF,
            app_data=bytes(data[(header_index + 1) * 4 : 36]),
            karotz=karotz,
        )
    pynab_blocks = blocks[
        header_index : LAST_USER_BLOCK - FIRST_USER_BLOCK + 1
    ]
    if all(block == BLANK_BLOCK for block in pynab_blocks):
        flags |= TagFlags.CLEAR
    else:
        flags |= TagFlags.FOREIGN_DATA
    return ST25TBContent(flags=flags, header_block=header_block, karotz=karotz)


def max_app_data_length(header_block: int) -> int:
    return (LAST_USER_BLOCK - header_block) * 4


def clear_blocks(header_block: int) -> bytes:
    """
    Blocks to write to erase pynab's data from header_block on: a block 7
    holding a Karotz value is kept, as pynab's header is then in block 8.
    """
    return BLANK_BLOCK.to_bytes(4, "little") * (
        LAST_USER_BLOCK - header_block + 1
    )


def encode_blocks(
    picture: int, app: int, data: Optional[bytes], header_block: int
) -> bytes:
    """
    Encode pynab's header and app data, to be written from header_block on
    (each block least significant byte first). Raises ValueError when the
    data does not fit.
    """
    max_length = max_app_data_length(header_block)
    header = struct.pack(
        "<I", (NABAZTAG_SIGNATURE << 16) | (picture << 8) | app
    )
    if data:
        if len(data) > max_length:
            raise ValueError(
                f"tag data is {len(data)} bytes, at most {max_length} fit"
            )
        data = bytes(data)
        # Add terminator.
        if len(data) < max_length:
            data += b"\xFF"
        # Pad to 32 bits boundaries.
        while len(data) % 4 > 0:
            data += b"\xFF"
    else:
        data = b"\xFF\xFF\xFF\xFF"
    return header + data
