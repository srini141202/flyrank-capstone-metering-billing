"""Creates two practice customers, one on Free and one on Pro.

Run it from the project folder: .venv/bin/python -m scripts.seed
"""

from sqlalchemy import Connection, insert, select

from app.config import Settings
from app.data.database import make_engine
from app.data.models import Plan, Subscription, Tenant
from app.logic.api_keys import generate_api_key, hash_api_key

# Customer name -> plan name.
PRACTICE_CUSTOMERS = {
    "Acme (practice)": "Free",
    "Globex (practice)": "Pro",
}


def practice_customers_exist(connection: Connection) -> bool:
    names = select(Tenant.id).where(Tenant.name.in_(PRACTICE_CUSTOMERS))
    return connection.scalar(names.limit(1)) is not None


def create_customer(connection: Connection, name: str, plan_name: str) -> str:
    """Save a tenant and its subscription, and return the tenant's real API key."""
    plan_id = connection.scalar(select(Plan.id).where(Plan.name == plan_name))
    api_key = generate_api_key()

    tenant_id = connection.scalar(
        insert(Tenant)
        .values(name=name, api_key_hash=hash_api_key(api_key))
        .returning(Tenant.id)
    )
    connection.execute(
        insert(Subscription).values(
            tenant_id=tenant_id, plan_id=plan_id, status="active"
        )
    )
    return api_key


def main() -> None:
    engine = make_engine(Settings())

    # One transaction: either both customers are saved or neither is.
    with engine.begin() as connection:
        if practice_customers_exist(connection):
            print("The practice customers already exist. Nothing was changed.")
            return

        api_keys = {
            name: create_customer(connection, name, plan_name)
            for name, plan_name in PRACTICE_CUSTOMERS.items()
        }

    # Printed only after the save has succeeded, so every key shown works.
    print("Copy these keys now. They cannot be shown again.")
    for name, api_key in api_keys.items():
        print(f"{name}, {PRACTICE_CUSTOMERS[name]}: {api_key}")


if __name__ == "__main__":
    main()
