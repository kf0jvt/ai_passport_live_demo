"""Entry point. Creates the Flask app and registers blueprints."""
import logging

from flask import Flask

from erphero.config import settings


def create_app() -> Flask:
    logging.basicConfig(level=settings.log_level)
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.secret_key = settings.flask_secret_key

    @app.route("/")
    def index():
        return "ERP Hero is running."

    # Blueprints (dashboard, record pages, agents, settings) are registered here as they are built.
    return app


app = create_app()

if __name__ == "__main__":
    app.run(port=settings.port, debug=False)
