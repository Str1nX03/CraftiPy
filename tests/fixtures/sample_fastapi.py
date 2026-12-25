from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI()


class Todo(BaseModel):
    title: str
    done: bool = False


@app.get("/todos")
def list_todos():
    """List all todos."""
    return []


@app.post("/todos")
def create_todo(todo: Todo):
    """Create a new todo."""
    return todo


@app.get("/todos/{item_id}")
def get_todo(item_id: int):
    """Get a todo by ID."""
    return {"id": item_id}
