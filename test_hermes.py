from config.groq_client import ask_hermes

if __name__ == "__main__":
    result = ask_hermes("Hello, how are you?")
    print(result)
