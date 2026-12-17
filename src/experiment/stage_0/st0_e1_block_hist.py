# Menuness's purpose, is to check the following :
# "Are there many delegation out of flash and menu-like periods?"
# So, not to short, which gives no information, and has set duration, such as 30 min, 1 hour, 1 day?
# These time durations are tied to the real-life time, and energey delegation doesn't need to obey them.
# But if they do, we can predict that's because tron's energy market will just set it so.
# Of course this is just a theory, we need to test them later on.
# We detect some very particular time durations, not really tied to any 'meaningful' real-life time.
# But, there is a caveat to this, and we really don't know what are 'meaningful' real-life time is.
# Most likely, is the energy market's choice, after all.
# So be check those values here.

if __name__ == "__main__":
    hurisitc_menu_choice = [
        (10 * 60) // 3,             # (10 minutes * 60 seconds) // (3 block per second) 10 minutes
        (15 * 60) // 3,             # (15 minutes * 60 seconds) // (3 block per second) 15 minutes
        (30 * 60) // 3,             # (30 minutes * 60 seconds) // (3 block per second) 30 minutes
        (60 * 60) // 3,             # (60 minutes * 60 seconds) // (3 block per second) 1 hour
        (3 * 60 * 60) // 3,         # 3 hours
        (6 * 60 * 60) // 3,         # 6 hours
        (12 * 60 * 60) // 3,        # 12 hours
        (24 * 60 * 60) // 3,        # 1 day
        (2 * 24 * 60 * 60) // 3,    # 2 days
        (3 * 24 * 60 * 60) // 3     # 3 days
    ]