import os
from app import app
from db import init_db, seed_packages

# Initialize database and packages on application startup
init_db()
seed_packages()

# Auto-seed realistic dummy data when running in DEMO_MODE
if os.environ.get("DEMO_MODE", "0") == "1":
    try:
        from seed_demo import seed_demo_data
        seed_demo_data(reset=False)
    except Exception as e:
        print(f"[DEMO SEED] Warning: {e}", flush=True)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5007)
