from datetime import datetime

# Returns the current local timestamp formatted as "YYYY-MM-DD HH:MM:SS".
def get_current_time():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
