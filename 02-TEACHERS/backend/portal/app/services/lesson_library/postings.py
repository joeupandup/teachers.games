"""Search-side posting masks. A bit is one public lesson in stable lesson-key order."""
from array import array
from collections import defaultdict
from itertools import product


class Builder:
    def __init__(self):
        self.rows = defaultdict(lambda: array("I"))

    def mark(self, key, ordinal):
        bucket = self.rows[key]
        if not bucket or bucket[-1] != ordinal:
            bucket.append(ordinal)

    def finish(self):
        out = {}
        for key, rows in self.rows.items():
            if len(rows) * 4 < rows[-1] // 8:
                out[key] = rows
            else:
                out[key] = pack(rows)
        return Postings(out)


class Postings:
    def __init__(self, masks):
        self.masks = masks
        self.keys_by_group = defaultdict(list)
        for k in masks:
            self.keys_by_group[k[0]].append(k)

    def mask(self, key):
        value = self.masks.get(key, 0)
        return pack(value) if isinstance(value, array) else value

    def stored_bytes(self):
        """Bytes in packed or sparse values, excluding Python dictionary overhead."""
        return sum(len(v) * 4 if isinstance(v, array) else (v.bit_length() + 7) // 8 for v in self.masks.values())

    def either(self, keys):
        out = 0
        for key in keys:
            out |= self.mask(key)
        return out

    def keys(self, group):
        return self.keys_by_group[group]

    def intersect(self, groups, scope):
        for group in groups:
            scope &= self.either(group)
            if not scope:
                break
        return scope


def pack(rows):
    data = bytearray(rows[-1] // 8 + 1)
    for row in rows:
        data[row >> 3] |= 1 << (row & 7)
    return int.from_bytes(data, "little")


def maximum(bits, scope):
    score = 0
    for i in range(len(bits) - 1, -1, -1):
        higher = scope & bits[i]
        if higher:
            score |= 1 << i
            scope = higher
    return score


def split_tiers(scope, conditions):
    """Disjoint masks ordered by half-slot count; wider than the candidate pool."""
    tiers = [scope]
    for mask, weight in conditions:
        expanded = [0] * (len(tiers) + weight)
        for level, tier in enumerate(tiers):
            expanded[level] |= tier & ~mask
            expanded[level + weight] |= tier & mask
        tiers = expanded
    return tiers


def add_bits(bits, mask, weight):
    """Add a nonnegative integer to every ordinal in the mask at word speed."""
    digit = 0
    while weight:
        if weight & 1:
            carry, i = mask, digit
            while carry:
                if i == len(bits):
                    bits.append(carry)
                    break
                carry, bits[i] = carry & bits[i], carry ^ bits[i]
                i += 1
        digit += 1
        weight >>= 1
        while weight and len(bits) < digit:
            bits.append(0)


def take(scope, bits, limit):
    """Select up to limit highest scores, breaking ties in lesson-key order."""
    if scope.bit_count() <= limit:
        return scope
    for i in range(len(bits) - 1, -1, -1):
        higher = scope & bits[i]
        n = higher.bit_count()
        if n == limit:
            return higher
        if n > limit:
            scope = higher
        elif n:
            return higher | take(scope & ~higher, bits[:i], limit - n)
    # At the last score tie, keep the first limit bits without visiting other IDs.
    out = 0
    for row in ordinal_iter(scope, limit):
        out |= 1 << row
    return out


def ordinal_iter(mask, limit=None):
    """Iterate set bits using short words, avoiding a large-int copy per lesson."""
    if not mask or limit == 0:
        return
    data = mask.to_bytes((mask.bit_length() + 7) // 8, "little")
    for offset in range(0, len(data), 8):
        word = int.from_bytes(data[offset:offset + 8], "little")
        while word:
            bit = word & -word
            yield offset * 8 + bit.bit_length() - 1
            if limit is not None:
                limit -= 1
                if limit == 0:
                    return
            word ^= bit
