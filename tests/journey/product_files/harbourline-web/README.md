# Harbourline — web

The web front end a shipper uses: ask for a quote, accept it, book against it. It serves the page
and passes `/api/...` to the booking service at `API_URL`.

    API_URL=http://127.0.0.1:8000 python3 -m web     # serves on port 3000
