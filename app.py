import os
import uvicorn
from api import app  # noqa: F401

try:
    import spaces

    @spaces.GPU
    def _zerogpu_ready():
        return True
except ImportError:
    pass

if __name__ == "__main__":
    port = int(os.getenv("PORT", "7860"))
    uvicorn.run(app, host="0.0.0.0", port=port)
