@echo off
setlocal
cd /d "%~dp0"
set UV_HTTP_TIMEOUT=300
set UV_CONCURRENT_DOWNLOADS=5
if not exist ".venv\Scripts\python.exe" (
    uv venv --python 3.12 .venv || exit /b 1
)
if not exist "dataset\data.yaml" (
    .venv\Scripts\python.exe local.py prepare || exit /b 1
)
uv pip install --python .venv\Scripts\python.exe --torch-backend=cu128 torch==2.9.1 torchvision==0.24.1 -r requirements.txt || exit /b 1
.venv\Scripts\python.exe -m unittest -v test_local || exit /b 1
.venv\Scripts\python.exe -c "import torch, flask, cv2, ultralytics; print('PyTorch', torch.__version__, 'Ultralytics', ultralytics.__version__); assert torch.cuda.is_available(), 'CUDA unavailable'; print('GPU:', torch.cuda.get_device_name(0), torch.ones(1, device='cuda').item())" || exit /b 1
echo CUDA verified. Run .venv\Scripts\python.exe local.py check to test the detector.
