import asyncio
import sys
import os

# Add current dir to path
sys.path.append(os.getcwd())

from tools.claw_commands import ClawCommandsTool

async def test_claw():
    print("Testing ClawCommandsTool integration...")
    tool = ClawCommandsTool()
    
    # Test listing commands
    print("\nListing first 5 commands:")
    result = await tool.list_commands()
    if result.success:
        for cmd in result.output[:5]:
            print(f"- {cmd['name']}: {cmd.get('responsibility', 'No description')}")
    else:
        print(f"Error listing commands: {result.error}")

    # Test searching for a command
    print("\nSearching for 'commit' command:")
    result = await tool.list_commands(query="commit")
    if result.success:
        for cmd in result.output:
            print(f"- {cmd['name']}: {cmd.get('source_hint')}")
    else:
        print(f"Error searching commands: {result.error}")

    # Test getting command info
    print("\nGetting info for 'add-dir':")
    result = await tool.get_command_info("add-dir")
    if result.success:
        print(f"Found: {result.output}")
    else:
        print(f"Error getting command info: {result.error}")

if __name__ == "__main__":
    asyncio.run(test_claw())
