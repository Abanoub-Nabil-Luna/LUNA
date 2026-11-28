"""On-demand screen capture; no background recording or persistence."""
from io import BytesIO


class CaptureUnavailable(RuntimeError):
    pass


def capture_png(region=None) -> bytes:
    """Return one PNG screenshot as bytes. region is (left, top, width, height)."""
    try:
        import mss
        from PIL import Image
    except ImportError as exc:
        raise CaptureUnavailable(
            "Install optional screen capture dependencies: pip install -r requirements-screen.txt"
        ) from exc
    with mss.mss() as screen:
        monitor = screen.monitors[1]
        if region is not None:
            if len(region) != 4:
                raise ValueError("region must be (left, top, width, height).")
            left, top, width, height = (int(v) for v in region)
            if width <= 0 or height <= 0:
                raise ValueError("Capture dimensions must be positive.")
            bounds = {
                "left": max(monitor["left"], left),
                "top": max(monitor["top"], top),
                "width": min(width, monitor["left"] + monitor["width"] - max(monitor["left"], left)),
                "height": min(height, monitor["top"] + monitor["height"] - max(monitor["top"], top)),
            }
            if bounds["width"] <= 0 or bounds["height"] <= 0:
                raise ValueError("The requested region is outside the screen.")
            monitor = bounds
        shot = screen.grab(monitor)
        image = Image.frombytes("RGB", shot.size, shot.rgb)
        output = BytesIO()
        image.save(output, format="PNG", optimize=True)
        return output.getvalue()
