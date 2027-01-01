from pathlib import Path
from workspace.main import graph

output_dir = Path("/Users/andrshv/PycharmProjects/ML_Practice/graphs")
output_dir.mkdir(parents=True, exist_ok=True)

output_path = output_dir / "graph.png"

png_bytes = graph.get_graph().draw_mermaid_png()
output_path.write_bytes(png_bytes)

print(f"Граф сохранён в: {output_path}")