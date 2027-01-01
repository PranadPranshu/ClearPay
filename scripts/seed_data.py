from core.config import Settings
from core.repository import Repository


def main() -> None:
    repository = Repository(Settings.load().database_url)
    try:
        repository.initialize()
        workspace_id = repository.create_workspace()
        print(
            f"Workspace {workspace_id} seeded with "
            f"{len(repository.list_vendors(workspace_id))} vendors and "
            f"{len(repository.list_purchase_orders(workspace_id))} purchase orders."
        )
    finally:
        repository.engine.dispose()


if __name__ == "__main__":
    main()
