import os

from web.server import serve

serve(os.environ.get("API_URL", "http://127.0.0.1:8000"),
      port=int(os.environ.get("PORT", "3000"))).serve_forever()
