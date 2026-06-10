import uvicorn
from backend import config

if __name__ == "__main__":
    print(f"============================================================")
    print(f" Starting FraudShield AI on http://{config.HOST}:{config.PORT}")
    print(f"============================================================")
    uvicorn.run("backend.main:app", host=config.HOST, port=config.PORT, reload=False)
