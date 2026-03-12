import os
from flask import Flask
from flask_cors import CORS
from .db import init_db


def create_app():
    app = Flask(
        __name__,
        static_folder="../frontend/build",
        static_url_path="/",
        template_folder="templates",
    )

    app.config["UPLOAD_FOLDER"] = os.environ.get("UPLOAD_FOLDER", "data/uploads")
    app.config["DB_PATH"] = os.environ.get("DB_PATH", "data/app.db")
    app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024  # 100MB

    # CRITICAL: Disable alphabetical key sorting in JSON responses.
    # Without this, Flask's jsonify() reorders dict keys alphabetically,
    # which destroys the document-order of extracted rows.
    app.json.sort_keys = False

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs("data", exist_ok=True)

    CORS(app)

    init_db(app.config["DB_PATH"])

    from .routes import api_bp
    app.register_blueprint(api_bp)

    @app.route("/", defaults={"path": ""})
    @app.route("/<path:path>")
    def serve_react(path):
        # Serve React build if it exists, otherwise serve index.html for SPA routing
        static_dir = app.static_folder
        if static_dir and os.path.exists(os.path.join(static_dir, path)):
            return app.send_static_file(path)
        if static_dir and os.path.exists(os.path.join(static_dir, "index.html")):
            return app.send_static_file("index.html")
        # Fallback: simple HTML page that tells user to build frontend
        return """
        <html><body style="font-family:sans-serif;padding:40px;">
        <h2>FinExtract</h2>
        <p>React frontend not built yet. Run <code>cd frontend && npm install && npm run build</code></p>
        <p>Or use the API directly at <code>/api/</code></p>
        </body></html>
        """, 200

    return app
