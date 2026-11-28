from fastapi import FastAPI, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text


app = FastAPI(title="Диспетчер")

@app.get(path="/")
async def test():

    return {"Ok": "ok"}