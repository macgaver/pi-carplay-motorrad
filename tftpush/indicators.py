"""Optional estimates from two small, unscaled luma patches. Never retain video."""
from .phone_status import Reading


def _bars(rows):
    """Four equally spaced bars on a common baseline with increasing heights."""
    for y in range(4, len(rows) - 3, 2):
        row = rows[y]
        for left in range(1, len(row) - 16):
            base = row[left - 1]
            if abs(row[left] - base) < 75:
                continue
            sign = 1 if row[left] > base else -1
            width = 1
            while left+width < len(row) and sign*(row[left+width] - base) > 50:
                width += 1
            if not 3 <= width <= 14:
                continue
            for pitch in range(width + 1, 2 * width + 1):
                if left + 4 * pitch >= len(row):
                    break
                xs = [left + width // 2 + i*pitch for i in range(4)]
                levels = [sign*(row[x] - base) for x in xs]
                if min(levels) < 16 or max(abs(row[x - pitch // 2] - base) for x in xs) > 22:
                    continue
                active = [v >= 75 for v in levels]
                if active != sorted(active, reverse=True) or any(60 < v < 75 for v in levels):
                    continue
                heights, bottoms = [], []
                for x, level in zip(xs, levels):
                    top = bottom = y
                    threshold = max(13, level * .48)
                    while top and sign*(rows[top-1][x] - base) >= threshold:
                        top -= 1
                    while bottom+1 < len(rows) and sign*(rows[bottom+1][x] - base) >= threshold:
                        bottom += 1
                    heights.append(bottom - top + 1)
                    bottoms.append(bottom)
                if (max(bottoms)-min(bottoms) <= 2 and .55*pitch <= heights[0] <= 1.35*pitch
                        and 1.8*pitch <= heights[-1] <= 2.8*pitch
                        and all(.18*pitch <= b-a <= .82*pitch for a, b in zip(heights, heights[1:]))):
                    return sum(active) * 25, max(bottoms), pitch, sign
    return None


def _battery(rows, bottom, pitch, sign):
    """Look below the bars for a horizontal battery outline with a right-hand cap."""
    pad = max(2, round(pitch / 4))
    for y in range(bottom + pitch, min(bottom + 5*pitch, len(rows) - pitch)):
        mid = rows[y]
        for x in range(pad, len(mid) - 3*pitch):
            base = mid[x-pad]
            if sign*(mid[x] - base) < 22 or sign*(mid[x-1] - base) >= 22:
                continue
            # Both vertical edges must reach the upper and lower quarters.
            for right in range(x + 3*pitch, min(x + 6*pitch, len(mid) - 4*pad)):
                if sign*(mid[right] - base) < 22 or sign*(mid[right+1] - base) >= 22:
                    continue
                # The terminal is outside the outline, with a gap before it.
                if not any(sign*(mid[i]-base) >= 18 and
                           all(sign*(rows[y+j][i]-base) < 18 for j in (-pitch//2, pitch//2))
                           for i in range(right+pad, right+3*pad+1)):
                    continue
                if any(sign*(rows[y+j][i] - base) < 18
                       for j in (-pitch//2, pitch//2) for i in (x, right)):
                    continue
                centre = (x+right)//2
                for half in range(max(4, (right-x)//5), (right-x)//3+1):
                    if y-half <= bottom or y+half+pad >= len(rows):
                        break
                    if any(sign*(rows[j][centre] - base) > 18 for j in (y-half-pad, y+half+pad)):
                        continue
                    if any(sign*(rows[j][right+1]-base) >= 20 for j in (y-half, y+half)):
                        continue
                    if not all(sign*(rows[j][i]-base) >= 20 for j in (y-half, y+half)
                               for i in range(x+half//2, right-half//2)):
                        continue
                    inside = [sign*(v-base) > 58 for v in mid[x+pad:right-pad+1]]
                    if inside and inside == sorted(inside, reverse=True):
                        return round(10 * sum(inside) / len(inside)) * 10
    return None


def estimate(frame):
    if frame.format.name not in ("yuv420p", "yuvj420p", "nv12") or frame.height < 240:
        return Reading()
    plane = frame.planes[0]
    data = memoryview(plane)
    stride = plane.line_size
    width, height = min(224, frame.width // 4), min(256, frame.height // 3)
    if stride < frame.width or width < 32:
        return Reading()
    for x in (0, frame.width - width):
        rows = [data[y*stride+x:y*stride+x+width] for y in range(height)]
        bars = _bars(rows)
        if bars:
            signal, bottom, pitch, sign = bars
            return Reading(signal=signal, battery=_battery(rows, bottom, pitch, sign))
    return Reading()
