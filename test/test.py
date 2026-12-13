import http.client

conn = http.client.HTTPSConnection("skyscanner-flights-travel-api.p.rapidapi.com")

headers = {
    'x-rapidapi-key': "8c97b731b6msh89a0f2561e50716p182dbdjsnc7d3c9cc26e3",
    'x-rapidapi-host': "skyscanner-flights-travel-api.p.rapidapi.com",
    'Content-Type': "application/json"
}

# Look up entity ID for Hanoi
conn.request("GET", "/flights/searchFlights?childrens=0&adults=1&countryCode=VN&originSkyId=HAN&destinationSkyId=SGN&originEntityId=128668079&destinationEntityId=95673379&date=2026-08-01&cabinClass=economy&infants=0&market=VN&currency=VND", headers=headers)

res = conn.getresponse()
data = res.read()

print(data.decode("utf-8"))