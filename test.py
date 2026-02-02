from notion_client import Client

# Initialize a client
notion = Client(auth="test")
print(f"notion.databases type: {type(notion.databases)}")
print(f"notion.databases methods: {[m for m in dir(notion.databases) if not m.startswith('_')]}")