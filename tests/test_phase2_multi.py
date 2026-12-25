from src.parser.backend_ast import extract_backend_contract, format_contract_for_prompt

# Multi-file: schemas.py + routes.py with APIRouter prefix
schemas = """
from pydantic import BaseModel

class Item(BaseModel):
    name: str
    price: float
"""

routes = '''
from fastapi import APIRouter
from schemas import Item

router = APIRouter(prefix="/api")

@router.post("/items")
def create_item(item: Item):
    return item

@router.get("/items/{item_id}")
def get_item(item_id: int):
    return {"id": item_id}
'''

contract = extract_backend_contract({
    'schemas.py': schemas,
    'routes.py': routes,
})
print('=== Multi-file + Router Prefix ===')
print('Framework:', contract.framework)
print('Models:', list(contract.models.keys()))
for ep in contract.endpoints:
    print(f'  {ep.method} {ep.path} -> {ep.function_name}')
    print(f'    body_schema: {[(f.name, f.type_hint) for f in ep.body_schema]}')
    print(f'    path_params: {ep.path_params}')
print()
print(format_contract_for_prompt(contract))
