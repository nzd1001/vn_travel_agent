import http.client

conn = http.client.HTTPSConnection("agoda-com.p.rapidapi.com")

headers = {
    'x-rapidapi-key': "8c97b731b6msh89a0f2561e50716p182dbdjsnc7d3c9cc26e3",
    'x-rapidapi-host': "agoda-com.p.rapidapi.com",
    'Content-Type': "application/json"
}

conn.request("GET", "/flights/auto-complete?query=HaNoi", headers=headers)

res = conn.getresponse()
data = res.read()

print(data.decode("utf-8"))