// Global state
let currentFile = null;
let isImageLoaded = false;
let currentBandDescriptions = null;

// DOM Elements
const fileInput = document.getElementById('fileInput');
const fileName = document.getElementById('fileName');
const bandCombo = document.getElementById('bandCombo');
const stretchType = document.getElementById('stretchType');
const renderBtn = document.getElementById('renderBtn');
const saveBtn = document.getElementById('saveBtn');
const displayImage = document.getElementById('displayImage');
const imageContainer = document.getElementById('imageContainer');
const loadingSpinner = document.getElementById('loadingSpinner');
const imageInfo = document.getElementById('imageInfo');
const toast = document.getElementById('toast');
const themeSelect = document.getElementById('themeSelect');
const modeSelect = document.getElementById('modeSelect');

function getAccentColor() {
    const value = getComputedStyle(document.documentElement)
        .getPropertyValue('--accent-color')
        .trim();
    return value || '#667eea';
}

function getControlBorderColor() {
    const value = getComputedStyle(document.documentElement)
        .getPropertyValue('--control-border')
        .trim();
    return value || '#ddd';
}

function applyTheme(themeName) {
    document.documentElement.dataset.theme = themeName;
    try {
        localStorage.setItem('tifBandViewerTheme', themeName);
    } catch (_) {
        // ignore
    }
}

function applyMode(modeName) {
    document.documentElement.dataset.mode = modeName;
    try {
        localStorage.setItem('tifBandViewerMode', modeName);
    } catch (_) {
        // ignore
    }
}

function initTheme() {
    if (!themeSelect) return;

    let saved = null;
    try {
        saved = localStorage.getItem('tifBandViewerTheme');
    } catch (_) {
        saved = null;
    }

    const theme = saved || 'purple';
    themeSelect.value = theme;
    applyTheme(theme);

    themeSelect.addEventListener('change', () => {
        applyTheme(themeSelect.value);
    });
}

function initMode() {
    if (!modeSelect) return;

    let saved = null;
    try {
        saved = localStorage.getItem('tifBandViewerMode');
    } catch (_) {
        saved = null;
    }

    const mode = saved || 'light';
    modeSelect.value = mode;
    applyMode(mode);

    modeSelect.addEventListener('change', () => {
        applyMode(modeSelect.value);
    });
}

// Event Listeners
fileInput.addEventListener('change', handleFileUpload);
renderBtn.addEventListener('click', renderImage);
saveBtn.addEventListener('click', saveImage);
initTheme();
initMode();
bandCombo.addEventListener('change', () => {
    if (isImageLoaded) {
        renderImage();
    }
});
stretchType.addEventListener('change', () => {
    if (isImageLoaded) {
        renderImage();
    }
});

// Show toast notification
function showToast(message, type = 'info') {
    toast.textContent = message;
    toast.className = `toast show ${type}`;
    setTimeout(() => {
        toast.className = 'toast';
    }, 3000);
}

// Handle file upload
async function handleFileUpload(event) {
    const file = event.target.files[0];
    if (!file) return;

    currentFile = file;
    fileName.textContent = `Selected: ${file.name}`;
    
    showToast('Uploading file...', 'info');

    const formData = new FormData();
    formData.append('file', file);

    try {
        const response = await fetch('/upload', {
            method: 'POST',
            body: formData
        });

        const data = await response.json();

        if (data.success) {
            showToast('File uploaded successfully!', 'success');
            renderBtn.disabled = false;
            
            // Display image info
            document.getElementById('dimensions').textContent = 
                `${data.info.width} × ${data.info.height} px`;
            document.getElementById('bands').textContent = data.info.bands;
            if (data.info.pixel_size && data.info.pixel_size.length === 2) {
                document.getElementById('pixelSize').textContent =
                    `${data.info.pixel_size[0]} , ${data.info.pixel_size[1]}`;
            } else {
                document.getElementById('pixelSize').textContent = '-';
            }
            document.getElementById('crs').textContent = data.info.crs;
            document.getElementById('dtype').textContent = data.info.dtype;
            imageInfo.style.display = 'block';

            currentBandDescriptions = data.info.band_descriptions || null;
            updateBandComboLabels(currentBandDescriptions);

            // Auto-render with default settings
            renderImage();
        } else {
            showToast(data.error || 'Upload failed', 'error');
        }
    } catch (error) {
        showToast('Upload failed: ' + error.message, 'error');
        console.error('Upload error:', error);
    }
}

function updateBandComboLabels(bandDescriptions) {
    if (!bandDescriptions || bandDescriptions.length < 3) {
        return;
    }

    const b1 = bandDescriptions[0] || 'Band 1';
    const b2 = bandDescriptions[1] || 'Band 2';
    const b3 = bandDescriptions[2] || 'Band 3';

    const labels = {
        'RGB': `${b1} / ${b2} / ${b3}`,
        'RBG': `${b1} / ${b3} / ${b2}`,
        'GRB': `${b2} / ${b1} / ${b3}`,
        'GBR': `${b2} / ${b3} / ${b1}`,
        'BRG': `${b3} / ${b1} / ${b2}`,
        'BGR': `${b3} / ${b2} / ${b1}`,
        'R': `${b1} only`,
        'G': `${b2} only`,
        'B': `${b3} only`,
    };

    Array.from(bandCombo.options).forEach((opt) => {
        if (labels[opt.value]) {
            opt.textContent = labels[opt.value];
        }
    });
}

// Render image with selected band combination
async function renderImage() {
    const combo = bandCombo.value;
    const stretch = stretchType.value;

    // Show loading spinner
    loadingSpinner.style.display = 'flex';
    displayImage.style.display = 'none';
    
    // Hide placeholder if exists
    const placeholder = imageContainer.querySelector('.placeholder');
    if (placeholder) {
        placeholder.style.display = 'none';
    }

    try {
        const response = await fetch('/render', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                band_combo: combo,
                stretch: stretch
            })
        });

        if (response.ok) {
            const blob = await response.blob();
            const imageUrl = URL.createObjectURL(blob);
            
            displayImage.src = imageUrl;
            displayImage.style.display = 'block';
            loadingSpinner.style.display = 'none';
            
            isImageLoaded = true;
            saveBtn.disabled = false;
            
            showToast('Image rendered successfully!', 'success');
        } else {
            const errorData = await response.json();
            throw new Error(errorData.error || 'Render failed');
        }
    } catch (error) {
        loadingSpinner.style.display = 'none';
        showToast('Render failed: ' + error.message, 'error');
        console.error('Render error:', error);
    }
}

// Save rendered image
async function saveImage() {
    const combo = bandCombo.value;
    const stretch = stretchType.value;

    showToast('Saving image...', 'info');

    try {
        const response = await fetch('/save', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                band_combo: combo,
                stretch: stretch
            })
        });

        const data = await response.json();

        if (data.success) {
            showToast(`Image saved: ${data.filename}`, 'success');
            
            // Trigger download
            const downloadLink = document.createElement('a');
            downloadLink.href = `/download/${data.filename}`;
            downloadLink.download = data.filename;
            document.body.appendChild(downloadLink);
            downloadLink.click();
            document.body.removeChild(downloadLink);
        } else {
            showToast(data.error || 'Save failed', 'error');
        }
    } catch (error) {
        showToast('Save failed: ' + error.message, 'error');
        console.error('Save error:', error);
    }
}

// Keyboard shortcuts
document.addEventListener('keydown', (event) => {
    // Ctrl/Cmd + S to save
    if ((event.ctrlKey || event.metaKey) && event.key === 's') {
        event.preventDefault();
        if (!saveBtn.disabled) {
            saveImage();
        }
    }
    
    // Ctrl/Cmd + R to render
    if ((event.ctrlKey || event.metaKey) && event.key === 'r') {
        event.preventDefault();
        if (!renderBtn.disabled) {
            renderImage();
        }
    }
});

// Drag and drop support
imageContainer.addEventListener('dragover', (event) => {
    event.preventDefault();
    imageContainer.style.borderColor = getAccentColor();
});

imageContainer.addEventListener('dragleave', () => {
    imageContainer.style.borderColor = getControlBorderColor();
});

imageContainer.addEventListener('drop', (event) => {
    event.preventDefault();
    imageContainer.style.borderColor = getControlBorderColor();
    
    const files = event.dataTransfer.files;
    if (files.length > 0 && files[0].name.match(/\.(tif|tiff)$/i)) {
        fileInput.files = files;
        handleFileUpload({ target: { files: files } });
    } else {
        showToast('Please drop a valid TIF file', 'error');
    }
});
