def word_count(text):
    if text.strip() == "":
        return 0
    return len(text.split())

print(word_count("hello world"))