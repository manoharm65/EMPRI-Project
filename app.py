from flask import Flask, render_template, request, jsonify, send_file
import rasterio
import numpy as np
from PIL import Image
import io
import os
from pathlib import Path
import re

from affine import Affine

app = Flask(__name__)

# Configure upload and output folders
UPLOAD_FOLDER = Path('uploads')
OUTPUT_FOLDER = Path('output')
UPLOAD_FOLDER.mkdir(exist_ok=True)
OUTPUT_FOLDER.mkdir(exist_ok=True)

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['OUTPUT_FOLDER'] = OUTPUT_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024  # 100MB max file size

# If an uploaded TIFF has no embedded georeferencing, rasterio/GDAL reports an
# identity transform and src.res becomes (1, 1). If you know your data's
# intended pixel size (e.g., as shown in ArcMap), set it here.
DEFAULT_PIXEL_SIZE = (0.013888889, 0.013888889)

# Store current image path
current_image_path = None
current_assumed_pixel_size: tuple[float, float] | None = None


def _safe_filename(filename: str) -> str:
    return Path(filename).name


def _band_descriptions(src: rasterio.io.DatasetReader) -> list[str]:
    descriptions = list(src.descriptions) if src.descriptions else []
    result: list[str] = []
    for idx in range(1, src.count + 1):
        desc = descriptions[idx - 1] if idx - 1 < len(descriptions) else None
        if desc is None or str(desc).strip() == "":
            result.append(f"Band {idx}")
        else:
            result.append(str(desc))
    return result


def _parse_band_combo(band_combo: str) -> list[int]:
    """Map UI combo to 1-based band indices in the source."""
    mapping = {
        'RGB': [1, 2, 3],
        'RBG': [1, 3, 2],
        'GRB': [2, 1, 3],
        'GBR': [2, 3, 1],
        'BRG': [3, 1, 2],
        'BGR': [3, 2, 1],
        'R': [1],
        'G': [2],
        'B': [3],
    }
    return mapping.get(band_combo, [1, 2, 3])


def _is_identity_transform(transform) -> bool:
    try:
        return transform == Affine.identity()
    except Exception:
        return False


_NUM_RE = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")


def _parse_float_list(value: object) -> list[float]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        out: list[float] = []
        for v in value:
            try:
                out.append(float(v))
            except Exception:
                continue
        return out
    s = str(value)
    return [float(m.group(0)) for m in _NUM_RE.finditer(s)]


def _extract_pixel_size(src: rasterio.io.DatasetReader) -> tuple[list[float], str]:
    """Best-effort pixel size extraction.

    Returns (pixel_size_xy, source) where source describes where values came from.
    """
    try:
        if src.transform is not None and not _is_identity_transform(src.transform):
            rx, ry = src.res
            return [float(abs(rx)), float(abs(ry))], 'transform'
    except Exception:
        pass

    # If rasterio reports identity transform, ArcMap may still show a cellsize
    # because it reads GeoTIFF tags directly. Try ModelPixelScaleTag.
    try:
        tiff_tags = src.tags(ns='TIFF') or {}
    except Exception:
        tiff_tags = {}

    for key in ('ModelPixelScaleTag', 'MODELPIXELSCALETAG'):
        if key in tiff_tags:
            vals = _parse_float_list(tiff_tags.get(key))
            if len(vals) >= 2 and vals[0] != 0 and vals[1] != 0:
                return [float(abs(vals[0])), float(abs(vals[1]))], 'tiff_tag'

    # Fallback: src.res (may be 1,1 if not georeferenced)
    try:
        rx, ry = src.res
        rx = float(abs(rx))
        ry = float(abs(ry))
        if rx == 1.0 and ry == 1.0 and (src.crs is None) and _is_identity_transform(src.transform):
            # No georeferencing found in the file. Use configured default.
            return [float(DEFAULT_PIXEL_SIZE[0]), float(DEFAULT_PIXEL_SIZE[1])], 'assumed_default'
        return [rx, ry], 'res_fallback'
    except Exception:
        return [float(DEFAULT_PIXEL_SIZE[0]), float(DEFAULT_PIXEL_SIZE[1])], 'assumed_default'


def normalize_band(band_data, stretch='minmax', percentile_range=(2, 98)):
    """Normalize band data to 0-255 range with different stretch options."""
    band_data = band_data.astype(np.float32)
    
    # Remove NaN and infinite values
    band_data = np.nan_to_num(band_data, nan=0.0, posinf=0.0, neginf=0.0)
    
    if stretch == 'minmax':
        # Min-max stretch
        min_val = np.min(band_data)
        max_val = np.max(band_data)
    elif stretch == 'percentile':
        # Percentile stretch (removes outliers)
        min_val = np.percentile(band_data, percentile_range[0])
        max_val = np.percentile(band_data, percentile_range[1])
    elif stretch == 'stddev':
        # Standard deviation stretch
        mean = np.mean(band_data)
        std = np.std(band_data)
        min_val = mean - 2 * std
        max_val = mean + 2 * std
    else:
        min_val = np.min(band_data)
        max_val = np.max(band_data)
    
    if max_val > min_val:
        normalized = (band_data - min_val) / (max_val - min_val) * 255
    else:
        normalized = np.zeros_like(band_data)
    
    return np.clip(normalized, 0, 255).astype(np.uint8)


def stretch_band_to_dtype(
    band_data,
    out_dtype,
    stretch='percentile',
    percentile_range=(2, 98),
):
    """Apply a contrast stretch and scale into the numeric range of out_dtype.

    This is used for GeoTIFF export so we can keep higher bit-depth (e.g., uint16)
    and avoid visible quality loss from 8-bit quantization.
    """
    band = band_data.astype(np.float32)
    band = np.nan_to_num(band, nan=0.0, posinf=0.0, neginf=0.0)

    if stretch == 'minmax':
        min_val = float(np.min(band))
        max_val = float(np.max(band))
    elif stretch == 'percentile':
        min_val = float(np.percentile(band, percentile_range[0]))
        max_val = float(np.percentile(band, percentile_range[1]))
    elif stretch == 'stddev':
        mean = float(np.mean(band))
        std = float(np.std(band))
        min_val = mean - 2 * std
        max_val = mean + 2 * std
    else:
        min_val = float(np.min(band))
        max_val = float(np.max(band))

    if np.issubdtype(out_dtype, np.integer):
        info = np.iinfo(out_dtype)
        out_min = float(info.min)
        out_max = float(info.max)
    else:
        # For float outputs, scale to 0..1 for easier display in GIS tools.
        out_min = 0.0
        out_max = 1.0

    if max_val > min_val:
        scaled = (band - min_val) / (max_val - min_val)
    else:
        scaled = np.zeros_like(band, dtype=np.float32)

    scaled = np.clip(scaled, 0.0, 1.0)
    scaled = out_min + scaled * (out_max - out_min)
    return scaled.astype(out_dtype)


def create_band_combination(tif_path, band_combo='RGB', stretch='percentile'):
    """
    Create RGB image from TIF bands based on combination.
    
    band_combo options:
    - 'RGB': Band 1 -> R, Band 2 -> G, Band 3 -> B
    - 'RBG': Band 1 -> R, Band 3 -> G, Band 2 -> B
    - 'GRB': Band 2 -> R, Band 1 -> G, Band 3 -> B
    - 'GBR': Band 2 -> R, Band 3 -> G, Band 1 -> B
    - 'BRG': Band 3 -> R, Band 1 -> G, Band 2 -> B
    - 'BGR': Band 3 -> R, Band 2 -> G, Band 1 -> B
    - 'R': Band 1 only (grayscale)
    - 'G': Band 2 only (grayscale)
    - 'B': Band 3 only (grayscale)
    """
    with rasterio.open(tif_path) as src:
        band_indices = _parse_band_combo(band_combo)
        if max(band_indices) > src.count:
            raise ValueError(f"Selected band combination requires band {max(band_indices)} but file has only {src.count} bands")

        # Read bands
        bands = [src.read(bi) for bi in band_indices]
        
        # Normalize for display
        bands_norm = [normalize_band(b, stretch) for b in bands]

        if len(bands_norm) == 1:
            r = g = b = bands_norm[0]
        else:
            r, g, b = bands_norm[0], bands_norm[1], bands_norm[2]
        
        # Stack into RGB image
        rgb_image = np.stack([r, g, b], axis=2)

        # Create PIL Image (mode inferred)
        img = Image.fromarray(rgb_image)
        
        return img


def create_rendered_geotiff_bytes(tif_path, band_combo='RGB', stretch='percentile') -> tuple[np.ndarray, dict, list[str]]:
    """Create a rendered (stretched) uint8 array + output raster profile preserving georeferencing.

    Returns:
        data: uint8 array shaped (count, height, width)
        profile: rasterio profile for writing GTiff
        out_band_descriptions: list of band descriptions for output bands
    """
    global current_assumed_pixel_size
    with rasterio.open(tif_path) as src:
        band_indices = _parse_band_combo(band_combo)
        if max(band_indices) > src.count:
            raise ValueError(
                f"Selected band combination requires band {max(band_indices)} but file has only {src.count} bands"
            )

        src_desc = _band_descriptions(src)

        # Keep export bit-depth similar to the source to avoid quality loss.
        src_dtype = np.dtype(src.dtypes[0])
        if np.issubdtype(src_dtype, np.integer):
            out_dtype = src_dtype
        else:
            out_dtype = np.dtype('float32')

        raw_bands = [src.read(bi) for bi in band_indices]
        rendered = [stretch_band_to_dtype(b, out_dtype, stretch=stretch) for b in raw_bands]

        # Output data shape should be (count, height, width)
        if len(rendered) == 1:
            out_data = rendered[0][np.newaxis, :, :]
            out_desc = [src_desc[band_indices[0] - 1]]
        else:
            out_data = np.stack([rendered[0], rendered[1], rendered[2]], axis=0)
            out_desc = [src_desc[band_indices[0] - 1], src_desc[band_indices[1] - 1], src_desc[band_indices[2] - 1]]

        out_profile = src.profile.copy()
        out_profile.update(
            driver='GTiff',
            dtype=str(out_dtype),
            count=int(out_data.shape[0]),
            width=src.width,
            height=src.height,
            compress='LZW',
        )

        # If the source has no georeferencing but we assumed a default pixel size,
        # write a transform so the exported GeoTIFF reports that pixel size.
        if (
            current_assumed_pixel_size
            and (src.crs is None)
            and _is_identity_transform(src.transform)
        ):
            px, py = current_assumed_pixel_size
            out_profile.update(transform=Affine(px, 0.0, 0.0, 0.0, -py, 0.0))

        # Helpful creation options for RGB rasters.
        if out_data.shape[0] == 3:
            out_profile.update(photometric='RGB')

        return out_data, out_profile, out_desc


@app.route('/')
def index():
    """Render main page."""
    return render_template('index.html')


@app.route('/upload', methods=['POST'])
def upload_file():
    """Upload TIF file."""
    global current_image_path, current_assumed_pixel_size
    
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'error': 'No file selected'}), 400
    
    if file and file.filename.lower().endswith(('.tif', '.tiff')):
        filename = _safe_filename(file.filename)
        filepath = app.config['UPLOAD_FOLDER'] / filename
        if filepath.exists():
            stem = filepath.stem
            suffix = filepath.suffix
            counter = 1
            while True:
                candidate = app.config['UPLOAD_FOLDER'] / f"{stem}_{counter}{suffix}"
                if not candidate.exists():
                    filepath = candidate
                    filename = filepath.name
                    break
                counter += 1
        file.save(filepath)
        current_image_path = filepath
        
        # Get image info
        with rasterio.open(filepath) as src:
            band_desc = _band_descriptions(src)
            pixel_size, pixel_size_source = _extract_pixel_size(src)
            current_assumed_pixel_size = None
            if pixel_size_source == 'assumed_default':
                current_assumed_pixel_size = (float(pixel_size[0]), float(pixel_size[1]))
            info = {
                'width': src.width,
                'height': src.height,
                'bands': src.count,
                'band_descriptions': band_desc,
                'crs': str(src.crs) if src.crs else 'Unknown',
                'dtype': str(src.dtypes[0]),
                'pixel_size': pixel_size,
                'pixel_size_source': pixel_size_source,
            }
        
        return jsonify({
            'success': True,
            'filename': filename,
            'info': info
        })
    else:
        return jsonify({'error': 'Invalid file format. Please upload a TIF file.'}), 400


@app.route('/render', methods=['POST'])
def render_image():
    """Render image with specified band combination."""
    global current_image_path
    
    if current_image_path is None:
        return jsonify({'error': 'No image uploaded'}), 400
    
    data = request.get_json()
    band_combo = data.get('band_combo', 'RGB')
    stretch = data.get('stretch', 'percentile')
    
    try:
        # Create band combination
        img = create_band_combination(current_image_path, band_combo, stretch)
        
        # Convert to bytes
        img_io = io.BytesIO()
        img.save(img_io, 'PNG')
        img_io.seek(0)
        
        return send_file(img_io, mimetype='image/png')
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/save', methods=['POST'])
def save_image():
    """Save rendered image to output folder."""
    global current_image_path
    
    if current_image_path is None:
        return jsonify({'error': 'No image uploaded'}), 400
    
    data = request.get_json()
    band_combo = data.get('band_combo', 'RGB')
    stretch = data.get('stretch', 'percentile')
    
    try:
        # Save the RENDERED image (stretched/normalized) as GeoTIFF so it matches the preview.
        input_filename = current_image_path.stem
        output_filename = f"{input_filename}_{band_combo}_{stretch}.tif"
        output_path = app.config['OUTPUT_FOLDER'] / output_filename

        out_data, out_profile, out_desc = create_rendered_geotiff_bytes(
            current_image_path,
            band_combo=band_combo,
            stretch=stretch,
        )

        with rasterio.open(output_path, 'w', **out_profile) as dst:
            dst.write(out_data)
            for idx, desc in enumerate(out_desc, start=1):
                dst.set_band_description(idx, desc)

            # Set color interpretation for 3-band outputs so viewers treat it as RGB.
            if out_data.shape[0] == 3:
                from rasterio.enums import ColorInterp
                dst.colorinterp = (ColorInterp.red, ColorInterp.green, ColorInterp.blue)
        
        return jsonify({
            'success': True,
            'filename': output_filename,
            'path': str(output_path)
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/download/<filename>')
def download_file(filename):
    """Download saved file."""
    filepath = app.config['OUTPUT_FOLDER'] / filename
    if filepath.exists():
        return send_file(filepath, as_attachment=True)
    else:
        return jsonify({'error': 'File not found'}), 404


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
