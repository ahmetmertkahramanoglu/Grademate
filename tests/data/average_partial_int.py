def average(numbers):
    if len(numbers) == 0:
        return 0
    return sum(numbers) // len(numbers)

print(average([1, 2, 3]))