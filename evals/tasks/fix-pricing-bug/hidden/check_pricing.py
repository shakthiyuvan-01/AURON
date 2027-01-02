from pricing import bulk_price

assert bulk_price(2, 9) == 18
assert bulk_price(2, 10) == 18
assert bulk_price(2, 49) == 88.2
assert bulk_price(2, 50) == 80
assert bulk_price(1.5, 100) == 120
