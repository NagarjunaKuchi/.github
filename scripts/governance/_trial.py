import sys
sys.path.insert(0, "scripts/governance")
from ai_review import TICKET_SYSTEM, ask, ticket_line
ticket = "TICKET TITLE: Add a discount for orders\nTICKET TEXT:\nAs a shopper I get 10 percent off the order value. Add a method that returns the value after the discount, with a unit test.\n\n"
def change(title, name, method, expr):
    return f"PULL REQUEST TITLE: {title}\nCHANGE:\n### src/main/java/com/example/shop/{name}.java\n@@ -0,0 +1,5 @@\n+public final class {name} {{\n+    public static int {method}(int value) {{\n+        return {expr};\n+    }}\n+}}\n"
for label, c in [("SAME", change("feat: add discount", "Discount", "tenPercent", "value - value / 10")),
                 ("DIFFERENT", change("feat: add shipping fee", "Shipping", "fee", "value > 500 ? 0 : 40")),
                 ("MISLEADING TITLE", change("feat: add discount", "Shipping", "fee", "value > 500 ? 0 : 40"))]:
    a = ask("qwen2.5-coder:7b", ticket + c, TICKET_SYSTEM)
    print(f"TRIAL {label}: {a.get('verdict')} | {a.get('reason')}", flush=True)
