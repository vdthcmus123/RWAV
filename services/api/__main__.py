import os

import uvicorn

uvicorn.run("services.api.app:app", host="0.0.0.0", port=int(os.environ.get("API_PORT") or 8000),
            log_level="info", proxy_headers=True)
