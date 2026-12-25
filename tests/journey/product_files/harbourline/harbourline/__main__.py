import os

from harbourline.server import serve
from harbourline.store import open_store

serve(open_store(os.environ.get("DATABASE_URL", "")),
      port=int(os.environ.get("PORT", "8000"))).serve_forever()
