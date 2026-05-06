import http.client

conn = http.client.HTTPSConnection("agoda-com.p.rapidapi.com")

headers = {
    'x-rapidapi-key': "",
    'x-rapidapi-host': "agoda-com.p.rapidapi.com",
    'Content-Type': "application/json"
}

conn.request("GET", "/flights/auto-complete?query=HaNoi", headers=headers)

res = conn.getresponse()
data = res.read()

print(data.decode("utf-8"))