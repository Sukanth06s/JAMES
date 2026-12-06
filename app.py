import os
import uvicorn
import gradio as gr
from api import app  # noqa: F401

try:
    import spaces
    gpu_decorator = spaces.GPU
except ImportError:
    def gpu_decorator(fn):
        return fn


@gpu_decorator
def _zerogpu_ping(_text: str = "ready") -> str:
    return "JAMES Ready"


with gr.Blocks(title="JAMES") as _zg_blocks:
    _btn = gr.Button("Status")
    _out = gr.Textbox()
    _btn.click(_zerogpu_ping, outputs=_out)

# Mount Gradio at /gradio so ZeroGPU detects @spaces.GPU while "/" keeps serving React static/
gr.mount_gradio_app(app, _zg_blocks, path="/gradio")

if __name__ == "__main__":
    # ZeroGPU uses 7861 internally; always serve the web app on 7860
    uvicorn.run(app, host="0.0.0.0", port=7860)
