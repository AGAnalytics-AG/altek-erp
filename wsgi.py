"""Entry point for gunicorn (Render) and for running locally with `python wsgi.py`."""
import os

from altek import create_app

app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=bool(os.environ.get("FLASK_DEBUG")))
