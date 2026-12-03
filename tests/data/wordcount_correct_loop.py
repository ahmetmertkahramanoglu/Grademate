def word_count(text):
    words = text.split()
    count = 0
    for w in words:
        count += 1
    return count

print(word_count("hello world"))