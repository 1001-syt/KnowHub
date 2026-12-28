from fastapi import FastAPI

app = FastAPI()


def lookup():
    return []


@app.get("/books")
def show():
    return lookup()
