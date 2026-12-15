"""Fake Payment Screenshot Detector - Simple Flask Web Application."""

import base64
import io
import os
from flask import Flask, render_template, request
from PIL import Image, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB upload limit

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png"}
ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG"}
FAKE_FILENAME_KEYWORDS = ("fake", "sample", "demo", "edited")


def make_preview_data_uri(img: Image.Image) -> str:
    """Create a compact base64 JPEG preview URI for display in the result box."""
    preview = ImageOps.exif_transpose(img).convert("RGB")
    preview.thumbnail((480, 720))
    buffer = io.BytesIO()
    preview.save(buffer, format="JPEG", quality=82)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def is_image_blurry(img: Image.Image) -> bool:
    """Return True if the image is very blurry and text is not clear.

    Uses scale-independent edge sharpness (top edge intensity & Laplacian
    variance) so small WhatsApp screenshots are NOT falsely flagged as blurry.
    """
    gray = ImageOps.exif_transpose(img).convert("L")
    width, height = gray.size

    # Crop a small outer border so filter edge artifacts do not skew stats.
    if width > 16 and height > 16:
        gray = gray.crop((4, 4, width - 4, height - 4))

    # 1. Laplacian variance
    laplacian = gray.filter(
        ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1, offset=128)
    )
    if laplacian.width > 8 and laplacian.height > 8:
        laplacian = laplacian.crop((2, 2, laplacian.width - 2, laplacian.height - 2))
    lap_var = ImageStat.Stat(laplacian).var[0]

    # 2. Top-0.5% edge strength (text glyphs produce crisp high-contrast edges)
    edges = gray.filter(ImageFilter.FIND_EDGES)
    if edges.width > 8 and edges.height > 8:
        edges = edges.crop((2, 2, edges.width - 2, edges.height - 2))
    hist = edges.histogram()
    total_pixels = sum(hist) or 1

    top_count = max(1, int(total_pixels * 0.005))
    remaining = top_count
    weighted_sum = 0
    for intensity in range(255, -1, -1):
        count = hist[intensity]
        if count >= remaining:
            weighted_sum += intensity * remaining
            break
        weighted_sum += intensity * count
        remaining -= count
    top_edge_avg = weighted_sum / top_count

    return top_edge_avg < 60.0 or (lap_var < 8.0 and top_edge_avg < 120.0)


def detect_screenshot(filename: str, file_bytes: bytes) -> dict:
    """Run strict rule-based detection on a single uploaded screenshot."""
    clean_name = os.path.basename(filename or "").strip()
    ext = os.path.splitext(clean_name.lower())[1]

    # Rule 1: Must be .jpg / .jpeg / .png and non-empty
    if not clean_name or not file_bytes or ext not in ALLOWED_EXTENSIONS:
        return {
            "verdict": "FAKE",
            "is_fake": True,
            "reason": "Not a valid image",
            "filename": clean_name or "Unknown file",
            "preview_uri": None,
        }

    # Verify the file actually decodes as a valid JPEG or PNG image
    try:
        with Image.open(io.BytesIO(file_bytes)) as img:
            if img.format not in ALLOWED_IMAGE_FORMATS:
                return {
                    "verdict": "FAKE",
                    "is_fake": True,
                    "reason": "Not a valid image",
                    "filename": clean_name,
                    "preview_uri": None,
                }
            img.load()
            preview_uri = make_preview_data_uri(img)
            blurry = is_image_blurry(img)
    except (UnidentifiedImageError, OSError, ValueError):
        return {
            "verdict": "FAKE",
            "is_fake": True,
            "reason": "Not a valid image",
            "filename": clean_name,
            "preview_uri": None,
        }

    # Rule 2: Filename contains fake, sample, demo, edited
    lower_name = clean_name.lower()
    if any(keyword in lower_name for keyword in FAKE_FILENAME_KEYWORDS):
        return {
            "verdict": "FAKE",
            "is_fake": True,
            "reason": "Fake file name",
            "filename": clean_name,
            "preview_uri": preview_uri,
        }

    # Rule 3: Image is very blurry + text is not clear
    if blurry:
        return {
            "verdict": "FAKE",
            "is_fake": True,
            "reason": "Blurry / Edited image",
            "filename": clean_name,
            "preview_uri": preview_uri,
        }

    # Rule 4 & 5: Clear and readable (small/WhatsApp size alone is REAL)
    return {
        "verdict": "REAL",
        "is_fake": False,
        "reason": "Clear original screenshot",
        "filename": clean_name,
        "preview_uri": preview_uri,
    }


@app.route("/", methods=["GET", "POST"])
def index():
    """Render the Fake Screenshot Detector page and handle screenshot checks."""
    result = None
    if request.method == "POST":
        uploaded = request.files.get("screenshot")
        if not uploaded or not uploaded.filename:
            result = {
                "verdict": "FAKE",
                "is_fake": True,
                "reason": "Not a valid image",
                "filename": "No file selected",
                "preview_uri": None,
            }
        else:
            file_bytes = uploaded.read()
            result = detect_screenshot(uploaded.filename, file_bytes)

    return render_template("index.html", result=result)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
application = app
