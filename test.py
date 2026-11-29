
from tools.tavily_tool import tavily_search



from tools.flight_tool import search_flights

# Test 1: Japan trip from Bangladesh
print("\n" + "=" * 80)
print("TEST 1: JAPAN TRIP FROM BANGLADESH")
print("=" * 80)

result = search_flights(
    "Plan a 7 days Japan trip from Bangladesh",
    limit=5
)

print(result)


# Test 2: Nepal trip from Bangalore
print("\n" + "=" * 80)
print("TEST 2: NEPAL TRIP FROM BANGALORE")
print("=" * 80)

result = search_flights(
    "Plan a 7 days trip from Bangalore to Nepal",
    limit=5
)

print(result)


# Test 3: Flights departing from Bangalore
print("\n" + "=" * 80)
print("TEST 3: FLIGHTS FROM BANGALORE")
print("=" * 80)

result = search_flights(
    "flights from Bangalore",
    limit=5
)

print(result)


# Test 4: Global flight information
print("\n" + "=" * 80)
print("TEST 4: GLOBAL FLIGHT INFORMATION")
print("=" * 80)

result = search_flights(
    "all country flight info",
    limit=5
)

print(result)

# Test 5: Flights departing from Bangladesh
print("\n" + "=" * 80)
print("TEST 5: FLIGHTS FROM BANGLADESH")
print("=" * 80)

result = search_flights(
    "flights from Bangladesh",
    limit=5
)

print(result)




# Test 6: Flights from Bangladesh to Dubai
print("\n" + "=" * 80)
print("TEST 6: BANGLADESH TO DUBAI")
print("=" * 80)

result = search_flights(
    "flights from Bangladesh to Dubai",
    limit=5
)

print(result)