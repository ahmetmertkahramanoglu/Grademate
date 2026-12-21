def factorial(n):
    result = 1
    for i in range(1, n + 1):
        result *= i
    return result

# 0 için 0 döndürür, yanlış
if __name__ == "__main__":
    n = 5
    print(0 if n == 0 else factorial(n))