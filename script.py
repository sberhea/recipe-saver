import os
from dotenv import load_dotenv
import json
import requests
from datetime import datetime
from anthropic import Anthropic
from notion_client import Client


load_dotenv()

# Configuration
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
NOTION_API_KEY = os.environ.get("NOTION_API_KEY")
NOTION_RECIPES_DB_ID = os.environ.get("NOTION_RECIPES_DATABASE_ID")
NOTION_INGREDIENTS_DB_ID = os.environ.get("NOTION_INGREDIENTS_DATABASE_ID")
NOTION_RECIPE_INGREDIENTS_DB_ID = os.environ.get("NOTION_RECIPE_INGREDIENTS_DATABASE_ID")
NOTION_RECEIPTS_DB_ID = os.environ.get("NOTION_RECEIPTS_DATABASE_ID")
NOTION_RECEIPT_ITEMS_DB_ID = os.environ.get("NOTION_RECEIPT_ITEMS_DATABASE_ID")

# Initialize clients
try:
    anthropic_client = Anthropic(api_key=ANTHROPIC_API_KEY)
    notion = Client(auth=NOTION_API_KEY, notion_version="2025-09-03")
    print("✓ Anthropic and Notion clients initialized successfully")
except Exception as e:
    print(f"Error initializing clients: {e}")
    notion = None
    anthropic_client = None


# Cache for data source IDs
_data_source_cache = {}


def get_data_source_id(database_id):
    """Get the data source ID from a database ID."""
    if database_id in _data_source_cache:
        return _data_source_cache[database_id]
    
    try:
        database = notion.databases.retrieve(database_id=database_id)
        if database.get('data_sources') and len(database['data_sources']) > 0:
            data_source_id = database['data_sources'][0]['id']
            _data_source_cache[database_id] = data_source_id
            return data_source_id
        return None
    except Exception as e:
        print(f"Error getting data source ID for database {database_id}: {e}")
        return None


def query_data_source(data_source_id, filter_params=None, start_cursor=None):
    """Query a data source using the new API."""
    try:
        body = {}
        if filter_params:
            body["filter"] = filter_params
        if start_cursor:
            body["start_cursor"] = start_cursor
        
        # Use the low-level request method to hit the data_sources endpoint
        response = notion.request(
            path=f"data_sources/{data_source_id}/query",
            method="POST",
            body=body
        )
        return response
    except Exception as e:
        print(f"Error querying data source {data_source_id}: {e}")
        return None


def extract_recipe_from_url(url):
    """Extract recipe from a URL using Claude to parse the webpage."""
    try:
        response = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'})
        response.raise_for_status()
        html_content = response.text[:25000]  # Reduced to save costs
        
        message = anthropic_client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1500,  # Reduced from 2000 to save on output costs
            messages=[{
                "role": "user",
                "content": f"""Extract the recipe information from this HTML and return it as JSON with this exact structure:
{{
    "title": "recipe title",
    "ingredients": [
        {{"item": "ingredient name", "quantity": "2", "unit": "cups", "notes": "diced"}},
        {{"item": "chicken breast", "quantity": "1", "unit": "lb", "notes": ""}}
    ],
    "instructions": ["step 1", "step 2", ...],
    "image_url": "url to main recipe image or null",
    "servings": "number of servings or null",
    "prep_time": "prep time or null",
    "cook_time": "cook time or null"
}}

For ingredients, parse out the quantity, unit, and ingredient name separately. Include any preparation notes like "diced", "chopped", etc.
Return ONLY the JSON, no other text.

HTML content:
{html_content}"""
            }]
        )
        
        recipe_json = message.content[0].text.strip()
        if recipe_json.startswith("```"):
            recipe_json = recipe_json.split("\n", 1)[1].rsplit("\n", 1)[0]
        
        recipe_data = json.loads(recipe_json)
        recipe_data['source_url'] = url
        return recipe_data
        
    except Exception as e:
        print(f"Error extracting recipe from URL: {e}")
        return None


def extract_recipe_from_image(image_path):
    """Extract recipe from an image using Claude Vision."""
    try:
        with open(image_path, 'rb') as f:
            import base64
            image_data = base64.standard_b64encode(f.read()).decode('utf-8')
        
        if image_path.lower().endswith('.png'):
            media_type = "image/png"
        elif image_path.lower().endswith(('.jpg', '.jpeg')):
            media_type = "image/jpeg"
        elif image_path.lower().endswith('.webp'):
            media_type = "image/webp"
        else:
            media_type = "image/jpeg"
        
        message = anthropic_client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1500,  # Reduced from 2000
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": image_data
                        }
                    },
                    {
                        "type": "text",
                        "text": """Extract the recipe information from this image and return it as JSON with this exact structure:
{
    "title": "recipe title",
    "ingredients": [
        {"item": "ingredient name", "quantity": "2", "unit": "cups", "notes": "diced"},
        {"item": "chicken breast", "quantity": "1", "unit": "lb", "notes": ""}
    ],
    "instructions": ["step 1", "step 2", ...],
    "servings": "number of servings or null",
    "prep_time": "prep time or null",
    "cook_time": "cook time or null"
}

For ingredients, parse out the quantity, unit, and ingredient name separately.
Return ONLY the JSON, no other text."""
                    }
                ]
            }]
        )
        
        recipe_json = message.content[0].text.strip()
        if recipe_json.startswith("```"):
            recipe_json = recipe_json.split("\n", 1)[1].rsplit("\n", 1)[0]
        
        recipe_data = json.loads(recipe_json)
        recipe_data['source_url'] = None
        recipe_data['image_url'] = None
        return recipe_data
        
    except Exception as e:
        print(f"Error extracting recipe from image: {e}")
        return None


def get_or_create_ingredient(ingredient_name):
    """Get existing ingredient from Notion or create a new one."""
    try:
        # Get data source ID for ingredients database
        data_source_id = get_data_source_id(NOTION_INGREDIENTS_DB_ID)
        if not data_source_id:
            print(f"Could not find data source for ingredients database")
            return None
        
        # Search for existing ingredient using new data source query
        filter_params = {
            "property": "Name",
            "title": {
                "equals": ingredient_name
            }
        }
        
        results = query_data_source(data_source_id, filter_params)
        
        if results and results.get('results'):
            return results['results'][0]['id']
        
        # Create new ingredient if it doesn't exist
        new_ingredient = notion.pages.create(
            parent={"database_id": NOTION_INGREDIENTS_DB_ID},
            properties={
                "Name": {
                    "title": [{"text": {"content": ingredient_name}}]
                },
                "Category": {
                    "select": {"name": "Uncategorized"}
                }
            }
        )
        
        print(f"  + Created new ingredient: {ingredient_name}")
        return new_ingredient['id']
        
    except Exception as e:
        print(f"Error with ingredient '{ingredient_name}': {e}")
        return None


def create_recipe_ingredient_link(recipe_id, recipe_name, ingredient_id, ingredient_name, quantity, unit, notes):
    """Create a link in the Recipe Ingredients junction table."""
    try:
        # Create a readable title for the junction table entry
        title = f"{recipe_name} → {ingredient_name}"
        
        notion.pages.create(
            parent={"database_id": NOTION_RECIPE_INGREDIENTS_DB_ID},
            properties={
                "Name": {
                    "title": [{"text": {"content": title}}]
                },
                "Recipe": {
                    "relation": [{"id": recipe_id}]
                },
                "Ingredient": {
                    "relation": [{"id": ingredient_id}]
                },
                "Quantity": {
                    "number": float(quantity) if quantity and quantity != "null" else None
                },
                "Unit": {
                    "rich_text": [{"text": {"content": unit or ""}}]
                },
                "Notes": {
                    "rich_text": [{"text": {"content": notes or ""}}]
                }
            }
        )
    except Exception as e:
        print(f"Error creating recipe ingredient link: {e}")


def save_recipe_to_notion(recipe_data):
    """Save the extracted recipe to Notion with ingredient relations."""
    try:
        # Prepare properties for Notion
        properties = {
            "Name": {
                "title": [{"text": {"content": recipe_data['title']}}]
            }
        }
        
        if recipe_data.get('servings'):
            properties["Servings"] = {"number": int(recipe_data['servings']) if str(recipe_data['servings']).isdigit() else None}
        
        if recipe_data.get('prep_time'):
            properties["Prep Time"] = {"rich_text": [{"text": {"content": recipe_data['prep_time']}}]}
        
        if recipe_data.get('cook_time'):
            properties["Cook Time"] = {"rich_text": [{"text": {"content": recipe_data['cook_time']}}]}
        
        if recipe_data.get('source_url'):
            properties["Source URL"] = {"url": recipe_data['source_url']}
        
        # Create page content with instructions
        children = []
        
        if recipe_data.get('image_url'):
            children.append({
                "object": "block",
                "type": "image",
                "image": {"type": "external", "external": {"url": recipe_data['image_url']}}
            })
        
        children.append({
            "object": "block",
            "type": "heading_2",
            "heading_2": {"rich_text": [{"text": {"content": "Instructions"}}]}
        })
        
        for instruction in recipe_data['instructions']:
            children.append({
                "object": "block",
                "type": "numbered_list_item",
                "numbered_list_item": {"rich_text": [{"text": {"content": instruction}}]}
            })
        
        # Create the recipe page
        new_recipe = notion.pages.create(
            parent={"database_id": NOTION_RECIPES_DB_ID},
            properties=properties,
            children=children
        )
        
        recipe_id = new_recipe['id']
        print(f"✓ Recipe '{recipe_data['title']}' created in Notion")
        
        # Now create ingredient links
        print(f"  Processing {len(recipe_data['ingredients'])} ingredients...")
        
        for ing in recipe_data['ingredients']:
            ingredient_name = ing.get('item', '').strip()
            if not ingredient_name:
                continue
            
            # Get or create the ingredient
            ingredient_id = get_or_create_ingredient(ingredient_name)
            
            if ingredient_id:
                # Create the recipe-ingredient link with readable name
                quantity = ing.get('quantity')
                unit = ing.get('unit', '')
                notes = ing.get('notes', '')
                
                create_recipe_ingredient_link(
                    recipe_id,
                    recipe_data['title'],
                    ingredient_id,
                    ingredient_name,
                    quantity, 
                    unit, 
                    notes
                )
        
        print(f"✓ All ingredients linked successfully!")
        print(f"  Recipe URL: {new_recipe['url']}")
        return new_recipe
        
    except Exception as e:
        print(f"Error saving recipe to Notion: {e}")
        return None


def extract_receipt_items(image_path):
    """Extract items from a receipt image using Claude Vision."""
    try:
        with open(image_path, 'rb') as f:
            import base64
            image_data = base64.standard_b64encode(f.read()).decode('utf-8')
        
        if image_path.lower().endswith('.png'):
            media_type = "image/png"
        elif image_path.lower().endswith(('.jpg', '.jpeg')):
            media_type = "image/jpeg"
        elif image_path.lower().endswith('.webp'):
            media_type = "image/webp"
        else:
            media_type = "image/jpeg"
        
        message = anthropic_client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=2000,  # Reduced from 3000
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": image_data
                        }
                    },
                    {
                        "type": "text",
                        "text": """Extract all items from this receipt and return as JSON with this structure:
{
    "store": "Store Name",
    "date": "YYYY-MM-DD",
    "total": 123.45,
    "items": [
        {
            "name": "item description",
            "quantity": 1,
            "unit_price": 4.99,
            "total_price": 4.99
        }
    ]
}

For each item:
- Clean up the item name (remove brand codes, standardize names)
- Extract quantity if shown (default to 1)
- Get unit price and total price
- Ignore non-food items like bags, tax lines, etc.

Return ONLY the JSON, no other text."""
                    }
                ]
            }]
        )
        
        receipt_json = message.content[0].text.strip()
        if receipt_json.startswith("```"):
            receipt_json = receipt_json.split("\n", 1)[1].rsplit("\n", 1)[0]
        
        receipt_data = json.loads(receipt_json)
        return receipt_data
        
    except Exception as e:
        print(f"Error extracting receipt: {e}")
        return None


def match_receipt_item_to_ingredient(item_name, all_ingredients):
    """Use Claude to match a receipt item to an existing ingredient."""
    try:
        # Limit ingredient list to first 100 items to reduce token usage
        ingredient_sample = all_ingredients[:100]
        ingredient_list = "\n".join([f"- {ing['name']}" for ing in ingredient_sample])
        
        message = anthropic_client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=50,  # Reduced from 200 - we only need one word back
            messages=[{
                "role": "user",
                "content": f"""Match this receipt item to one of the ingredients in my list, or suggest "NEW" if no good match exists.

Receipt item: "{item_name}"

My ingredients:
{ingredient_list}

Return ONLY the exact ingredient name from the list, or "NEW" if no match. No other text."""
            }]
        )
        
        match = message.content[0].text.strip()
        
        # Find the ingredient ID
        for ing in all_ingredients:
            if ing['name'].lower() == match.lower():
                return ing['id'], ing['name']
        
        return None, match
        
    except Exception as e:
        print(f"Error matching ingredient: {e}")
        return None, "NEW"


def get_all_ingredients():
    """Fetch all ingredients from Notion."""
    try:
        # Get data source ID for ingredients database
        data_source_id = get_data_source_id(NOTION_INGREDIENTS_DB_ID)
        if not data_source_id:
            print(f"Could not find data source for ingredients database")
            return []
        
        all_ingredients = []
        has_more = True
        start_cursor = None
        
        while has_more:
            results = query_data_source(data_source_id, start_cursor=start_cursor)
            
            if not results:
                break
            
            for page in results['results']:
                name = page['properties']['Name']['title'][0]['text']['content'] if page['properties']['Name']['title'] else "Unknown"
                all_ingredients.append({
                    'id': page['id'],
                    'name': name
                })
            
            has_more = results.get('has_more', False)
            start_cursor = results.get('next_cursor')
        
        return all_ingredients
        
    except Exception as e:
        print(f"Error fetching ingredients: {e}")
        return []


def save_receipt_to_notion(receipt_data, image_path):
    """Save receipt and items to Notion, matching to existing ingredients."""
    try:
        # Create receipt page
        receipt_properties = {
            "Name": {
                "title": [{"text": {"content": f"{receipt_data['store']} - {receipt_data['date']}"}}]
            },
            "Date": {
                "date": {"start": receipt_data['date']}
            },
            "Store": {
                "select": {"name": receipt_data['store']}
            },
            "Total Amount": {
                "number": float(receipt_data['total'])
            }
        }
        
        new_receipt = notion.pages.create(
            parent={"database_id": NOTION_RECEIPTS_DB_ID},
            properties=receipt_properties
        )
        
        receipt_id = new_receipt['id']
        print(f"✓ Receipt from {receipt_data['store']} created")
        
        # Get all existing ingredients for matching
        print("  Fetching ingredients for matching...")
        all_ingredients = get_all_ingredients()
        
        # Process each receipt item
        print(f"  Processing {len(receipt_data['items'])} items...")
        matched_count = 0
        new_count = 0
        
        for item in receipt_data['items']:
            # Try to match to existing ingredient
            ingredient_id, matched_name = match_receipt_item_to_ingredient(
                item['name'], 
                all_ingredients
            )
            
            if ingredient_id:
                matched_count += 1
                print(f"    ✓ Matched: {item['name']} → {matched_name}")
            else:
                new_count += 1
                print(f"    ? New item: {item['name']}")
                # Create new ingredient
                ingredient_id = get_or_create_ingredient(item['name'])
                if ingredient_id:
                    all_ingredients.append({'id': ingredient_id, 'name': item['name']})
            
            # Create receipt item
            if ingredient_id:
                item_properties = {
                    "Name": {
                        "title": [{"text": {"content": item['name']}}]
                    },
                    "Receipt": {
                        "relation": [{"id": receipt_id}]
                    },
                    "Ingredient": {
                        "relation": [{"id": ingredient_id}]
                    },
                    "Quantity": {
                        "number": float(item.get('quantity', 1))
                    },
                    "Unit Price": {
                        "number": float(item.get('unit_price', 0))
                    },
                    "Total Price": {
                        "number": float(item.get('total_price', 0))
                    }
                }
                
                notion.pages.create(
                    parent={"database_id": NOTION_RECEIPT_ITEMS_DB_ID},
                    properties=item_properties
                )
                
                # Update ingredient's average cost
                try:
                    notion.pages.update(
                        page_id=ingredient_id,
                        properties={
                            "Last Purchase Price": {"number": float(item.get('unit_price', 0))},
                            "Last Purchase Date": {"date": {"start": receipt_data['date']}}
                        }
                    )
                except:
                    pass
        
        print(f"\n✓ Receipt saved! Matched: {matched_count}, New: {new_count}")
        print(f"  Receipt URL: {new_receipt['url']}")
        return new_receipt
        
    except Exception as e:
        print(f"Error saving receipt: {e}")
        return None


def main():
    """Main function to run the recipe/receipt saver."""
    print("=== Recipe & Receipt Saver for Notion ===\n")
    
    # Check for required API keys
    if not ANTHROPIC_API_KEY:
        print("Error: ANTHROPIC_API_KEY environment variable not set")
        return
    if not NOTION_API_KEY:
        print("Error: NOTION_API_KEY environment variable not set")
        return
    
    print("What would you like to do?")
    print("1. Save recipe from URL")
    print("2. Save recipe from image")
    print("3. Process receipt")
    
    choice = input("\nEnter choice (1-3): ").strip()
    
    if choice == '1':
        if not NOTION_RECIPES_DB_ID or not NOTION_INGREDIENTS_DB_ID or not NOTION_RECIPE_INGREDIENTS_DB_ID:
            print("Error: Recipe database environment variables not set")
            return
        
        url = input("Enter the recipe URL: ").strip()
        print(f"\nExtracting recipe from {url}...")
        recipe_data = extract_recipe_from_url(url)
        
        if recipe_data:
            print(f"\n✓ Extracted: {recipe_data['title']}")
            print(f"  Ingredients: {len(recipe_data['ingredients'])}")
            print(f"  Instructions: {len(recipe_data['instructions'])} steps\n")
            save_recipe_to_notion(recipe_data)
    
    elif choice == '2':
        if not NOTION_RECIPES_DB_ID or not NOTION_INGREDIENTS_DB_ID or not NOTION_RECIPE_INGREDIENTS_DB_ID:
            print("Error: Recipe database environment variables not set")
            return
        
        image_path = input("Enter the path to the recipe image: ").strip()
        if not os.path.exists(image_path):
            print(f"Error: File not found: {image_path}")
            return
        
        print(f"\nExtracting recipe from {image_path}...")
        recipe_data = extract_recipe_from_image(image_path)
        
        if recipe_data:
            print(f"\n✓ Extracted: {recipe_data['title']}")
            print(f"  Ingredients: {len(recipe_data['ingredients'])}")
            print(f"  Instructions: {len(recipe_data['instructions'])} steps\n")
            save_recipe_to_notion(recipe_data)
    
    elif choice == '3':
        if not NOTION_RECEIPTS_DB_ID or not NOTION_RECEIPT_ITEMS_DB_ID or not NOTION_INGREDIENTS_DB_ID:
            print("Error: Receipt database environment variables not set")
            return
        
        image_path = input("Enter the path to the receipt image: ").strip()
        if not os.path.exists(image_path):
            print(f"Error: File not found: {image_path}")
            return
        
        print(f"\nExtracting receipt from {image_path}...")
        receipt_data = extract_receipt_items(image_path)
        
        if receipt_data:
            print(f"\n✓ Extracted receipt from {receipt_data['store']}")
            print(f"  Date: {receipt_data['date']}")
            print(f"  Total: ${receipt_data['total']:.2f}")
            print(f"  Items: {len(receipt_data['items'])}\n")
            save_receipt_to_notion(receipt_data, image_path)
    
    else:
        print("Invalid choice")


if __name__ == "__main__":
    main()