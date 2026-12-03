"""Lance le service de la version ordinateur : uniquement sur l'adresse locale, jamais visible depuis le reseau."""
import os

import uvicorn

os.environ["COMPTA_MODE"] = "local"

if __name__ == "__main__":
    uvicorn.run("api.app:app", host="127.0.0.1", port=int(os.environ["COMPTA_PORT"]), log_level="warning", access_log=False)
