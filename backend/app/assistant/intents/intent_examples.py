from __future__ import annotations

from dataclasses import dataclass


# Examples write a name as {person}, {place} or {city}; embedding expands the marker to that kind's
# placeholder, the same one a phrase gets in place of every name Alfred knows (name_masking.py), so
# real names never reach the index.
PLACEHOLDER_BY_KIND = {"person": "Casey", "place": "Cafe Example", "city": "Lisbon"}


@dataclass(frozen=True)
class IntentExample:
    id: int
    text: str
    intent: str

    @property
    def embed_text(self) -> str:
        text = self.text
        for kind, placeholder in PLACEHOLDER_BY_KIND.items():
            text = text.replace("{" + kind + "}", placeholder)
        return text


INTENT_EXAMPLES: list[IntentExample] = [
    # --- task.add ---
    IntentExample(id=1,  text="Remind me to call {person} tomorrow", intent="task.add"),
    IntentExample(id=2,  text="Add a task to buy groceries", intent="task.add"),
    IntentExample(id=3,  text="Create a to-do: review the pull requests", intent="task.add"),
    IntentExample(id=4,  text="I need to schedule a dentist appointment", intent="task.add"),
    IntentExample(id=5,  text="Don't forget to pay the electricity bill", intent="task.add"),
    IntentExample(id=6,  text="Add buy flights to {city} to my task list", intent="task.add"),
    IntentExample(id=7,  text="Remind me to send the weekly report on Friday", intent="task.add"),
    IntentExample(id=8,  text="Task: prepare slides for the Monday presentation", intent="task.add"),
    IntentExample(id=9,  text="I have to renew my passport", intent="task.add"),
    IntentExample(id=10, text="New task: follow up with the client about the proposal", intent="task.add"),
    IntentExample(id=159, text="I need to buy milk on Monday", intent="shopping.add"),
    IntentExample(id=160, text="I have to pick up the kids after school today", intent="task.add"),
    IntentExample(id=161, text="Need to get a haircut this week", intent="task.add"),
    IntentExample(id=162, text="I should call the bank tomorrow morning", intent="task.add"),
    IntentExample(id=163, text="Don't let me forget to water the plants on Sunday", intent="task.add"),
    IntentExample(id=164, text="Buy a birthday present for mom before Friday", intent="task.add"),
    IntentExample(id=165, text="I need to take out the trash tonight", intent="task.add"),
    IntentExample(id=276, text="Create the task Take out the trash, once a week", intent="task.add"),
    IntentExample(id=277, text="Add a recurring task to water the plants every week", intent="task.add"),
    IntentExample(id=278, text="Remind me to take out the trash every week", intent="task.add"),
    IntentExample(id=279, text="Create a weekly task to clean the kitchen", intent="task.add"),
    IntentExample(id=280, text="Add a task to pay rent every month", intent="task.add"),
    IntentExample(id=281, text="I need to do laundry every week", intent="task.add"),
    IntentExample(id=317, text="Add a task to buy flixbus tickets, 10 min, on the phone", intent="task.add"),
    IntentExample(id=318, text="Task: write the monthly report, about 2 hours, at the computer", intent="task.add"),
    IntentExample(id=319, text="Remind me to fix the shelf this weekend, 30 minutes, at home", intent="task.add"),
    IntentExample(id=428, text="Create a task, replace the kitchen light bulb", intent="task.add"),
    IntentExample(id=429, text="Create a low priority task, clean the air conditioner filter", intent="task.add"),
    IntentExample(id=430, text="Add a high priority task to call the plumber", intent="task.add"),

    # --- task.list ---
    IntentExample(id=11, text="What are my pending tasks?", intent="task.list"),
    IntentExample(id=12, text="Show me my to-do list", intent="task.list"),
    IntentExample(id=13, text="What do I have to do today?", intent="task.list"),
    IntentExample(id=14, text="List my high priority tasks", intent="task.list"),
    IntentExample(id=15, text="What tasks are overdue?", intent="task.list"),
    IntentExample(id=16, text="Show all my open tasks", intent="task.list"),
    IntentExample(id=17, text="Give me a summary of everything I need to do", intent="task.list"),
    IntentExample(id=18, text="What's on my task list?", intent="task.list"),

    # --- task.update ---
    IntentExample(id=19, text="Update task 42 to high priority", intent="task.update"),
    IntentExample(id=20, text="Change the deadline of task 7 to next Friday", intent="task.update"),
    IntentExample(id=21, text="Mark task 3 as in progress", intent="task.update"),
    IntentExample(id=22, text="Set task 5 status to blocked", intent="task.update"),
    IntentExample(id=23, text="Rename task 10 to fix the login bug", intent="task.update"),
    IntentExample(id=24, text="Edit task 2 and set priority to low", intent="task.update"),

    # --- task.complete ---
    IntentExample(id=25, text="Mark task 5 as done", intent="task.complete"),
    IntentExample(id=26, text="Complete task 12", intent="task.complete"),
    IntentExample(id=27, text="I finished task 8, mark it done", intent="task.complete"),
    IntentExample(id=28, text="Task 3 is complete", intent="task.complete"),
    IntentExample(id=29, text="Check off task 6", intent="task.complete"),
    IntentExample(id=30, text="I'm done with task 9", intent="task.complete"),

    # --- task.skip ---
    IntentExample(id=423, text="Skip task 5 this week", intent="task.skip"),
    IntentExample(id=424, text="I won't do task 12", intent="task.skip"),
    IntentExample(id=425, text="Skip task 8, I was travelling", intent="task.skip"),
    IntentExample(id=426, text="I didn't do task 3 and I'm not going to", intent="task.skip"),
    IntentExample(id=427, text="Mark task 6 as skipped", intent="task.skip"),

    # --- task.delete ---
    IntentExample(id=31, text="Delete task 10", intent="task.delete"),
    IntentExample(id=32, text="Remove task 3 from my list", intent="task.delete"),
    IntentExample(id=33, text="Cancel task 6", intent="task.delete"),
    IntentExample(id=34, text="Get rid of task 9", intent="task.delete"),
    IntentExample(id=35, text="Drop task 4, it's not needed anymore", intent="task.delete"),

    # --- note.add ---
    IntentExample(id=36, text="Take a note: meeting insights from today", intent="note.add"),
    IntentExample(id=37, text="Save this for later: the API key is abc123", intent="note.add"),
    IntentExample(id=38, text="Note: remember to check the deployment logs", intent="note.add"),
    IntentExample(id=39, text="Write down book recommendations from {person}", intent="note.add"),
    IntentExample(id=40, text="Jot this down: recipe for banana bread", intent="note.add"),
    IntentExample(id=41, text="Add a note about the architecture decision we made", intent="note.add"),
    IntentExample(id=42, text="Keep note: the meeting is at 2pm next Thursday", intent="note.add"),
    IntentExample(id=43, text="I want to remember this: always use async sessions in SQLAlchemy", intent="note.add"),
    IntentExample(id=203, text="Create a note to move all LLM calls from n8n to FastAPI", intent="note.add"),
    IntentExample(id=204, text="Create a note about refactoring the auth middleware", intent="note.add"),
    IntentExample(id=205, text="Make a note to review the deployment pipeline", intent="note.add"),
    IntentExample(id=206, text="Make a note: switch the database to async connections", intent="note.add"),
    IntentExample(id=207, text="Create a note to migrate the worker jobs to the new queue", intent="note.add"),
    IntentExample(id=288, text="Add a note: redo the language review exercise, not just the web portal version, and re-record the shadowing practice", intent="note.add"),

    # --- note.search ---
    IntentExample(id=44, text="Find my note about the API", intent="note.search"),
    IntentExample(id=45, text="Search for notes on travel", intent="note.search"),
    IntentExample(id=46, text="Do I have a note about Python tips?", intent="note.search"),
    IntentExample(id=47, text="Look for notes mentioning budget planning", intent="note.search"),
    IntentExample(id=48, text="Find notes related to the Docker setup", intent="note.search"),
    IntentExample(id=49, text="Search my notes for the password manager setup", intent="note.search"),

    # --- note.list ---
    IntentExample(id=50, text="Show all my notes", intent="note.list"),
    IntentExample(id=51, text="List recent notes", intent="note.list"),
    IntentExample(id=52, text="What notes do I have?", intent="note.list"),
    IntentExample(id=53, text="Display my saved notes", intent="note.list"),
    IntentExample(id=54, text="Give me all my notes", intent="note.list"),

    # --- note.update ---
    IntentExample(id=55, text="Edit note 3", intent="note.update"),
    IntentExample(id=56, text="Update the content of note 7", intent="note.update"),
    IntentExample(id=57, text="Change note 2 to include the new steps", intent="note.update"),
    IntentExample(id=58, text="Append to note 5: also check the staging environment", intent="note.update"),

    # --- note.delete ---
    IntentExample(id=59, text="Delete note 4", intent="note.delete"),
    IntentExample(id=60, text="Remove note 2", intent="note.delete"),
    IntentExample(id=61, text="Erase note 5, I don't need it anymore", intent="note.delete"),
    IntentExample(id=62, text="Get rid of note 8", intent="note.delete"),

    # --- event.add ---
    IntentExample(id=63, text="Schedule a meeting with {person} on Monday at 3pm", intent="event.add"),
    IntentExample(id=64, text="Add dentist appointment next Tuesday at 10am", intent="event.add"),
    IntentExample(id=65, text="Create a calendar event for team sync tomorrow", intent="event.add"),
    IntentExample(id=66, text="Book a call with the client on Friday at 2pm", intent="event.add"),
    IntentExample(id=67, text="Block 2pm to 3pm tomorrow for focused work", intent="event.add"),
    IntentExample(id=68, text="Put a reminder for the product review on Thursday", intent="event.add"),
    IntentExample(id=69, text="Schedule gym session every Monday at 7am", intent="event.add"),
    IntentExample(id=70, text="Add a recurring standup meeting every weekday at 9am", intent="event.add"),
    IntentExample(id=153, text="Can you create an event for next Sunday at 3pm?", intent="event.add"),
    IntentExample(id=154, text="Can you add something to my calendar for Saturday?", intent="event.add"),
    IntentExample(id=155, text="I need to create an event called team lunch next Friday", intent="event.add"),
    IntentExample(id=156, text="Please add a 1-hour event for the capoeira class on Sunday", intent="event.add"),
    IntentExample(id=157, text="Can you put a birthday party on my calendar for next Saturday at 6pm?", intent="event.add"),
    IntentExample(id=158, text="I have a doctor visit next Monday at 9am, can you add it?", intent="event.add"),

    # --- event.list ---
    IntentExample(id=71, text="What's on my calendar today?", intent="event.list"),
    IntentExample(id=72, text="Show my schedule for next week", intent="event.list"),
    IntentExample(id=73, text="What events do I have this week?", intent="event.list"),
    IntentExample(id=74, text="Am I free on Thursday afternoon?", intent="event.list"),
    IntentExample(id=75, text="What meetings do I have tomorrow?", intent="event.list"),
    IntentExample(id=76, text="Show my upcoming events", intent="event.list"),
    IntentExample(id=77, text="What does my calendar look like this month?", intent="event.list"),

    # --- event.update ---
    IntentExample(id=78, text="Move event 5 to 4pm", intent="event.update"),
    IntentExample(id=79, text="Reschedule event 3 to next Monday", intent="event.update"),
    IntentExample(id=80, text="Change the dentist appointment to Wednesday", intent="event.update"),
    IntentExample(id=81, text="Update event 7, change title to sprint planning", intent="event.update"),
    IntentExample(id=82, text="Postpone the team sync by one hour", intent="event.update"),

    # --- event.delete ---
    IntentExample(id=83, text="Cancel event 2", intent="event.delete"),
    IntentExample(id=84, text="Delete the meeting scheduled on Tuesday", intent="event.delete"),
    IntentExample(id=85, text="Remove event 4 from my calendar", intent="event.delete"),
    IntentExample(id=86, text="Cancel the gym session on Friday", intent="event.delete"),
    IntentExample(id=87, text="I need to cancel my dentist appointment", intent="event.delete"),

    # --- finance.transaction_add ---
    IntentExample(id=88,  text="I spent 45 dollars at the supermarket", intent="finance.transaction_add"),
    IntentExample(id=89,  text="Add an expense: coffee shop 8 euros", intent="finance.transaction_add"),
    IntentExample(id=90,  text="Record income of 2000 from freelancing this month", intent="finance.transaction_add"),
    IntentExample(id=91,  text="Log a payment of 120 for the electricity bill", intent="finance.transaction_add"),
    IntentExample(id=92,  text="Track expense: Netflix subscription 15.99", intent="finance.transaction_add"),
    IntentExample(id=93,  text="I received a salary of 3500 euros", intent="finance.transaction_add"),
    IntentExample(id=94,  text="Add transaction: lunch 12.50 euros", intent="finance.transaction_add"),
    IntentExample(id=95,  text="Just paid 60 for a taxi ride", intent="finance.transaction_add"),
    IntentExample(id=96,  text="Bought new headphones for 150 euros", intent="finance.transaction_add"),
    IntentExample(id=208, text="I spent 10 euros at Pingo Doce today", intent="finance.transaction_add"),
    IntentExample(id=209, text="Paid 25 euros at Lidl yesterday", intent="finance.transaction_add"),
    IntentExample(id=210, text="I bought groceries at the supermarket, spent 40 euros", intent="finance.transaction_add"),
    IntentExample(id=211, text="Spent 8 euros on lunch at the bakery", intent="finance.transaction_add"),
    IntentExample(id=212, text="I paid 15 euros at the pharmacy today", intent="finance.transaction_add"),
    IntentExample(id=213, text="Just spent 30 euros at Continente", intent="finance.transaction_add"),
    IntentExample(id=214, text="I paid for groceries at the store, 22 euros", intent="finance.transaction_add"),
    IntentExample(id=215, text="I spent 5 euros on coffee this morning", intent="finance.transaction_add"),
    IntentExample(id=261, text="I spent 70 euros at the OMG Gym today", intent="finance.transaction_add"),
    IntentExample(id=262, text="Paid 40 euros for my gym membership this month", intent="finance.transaction_add"),
    IntentExample(id=263, text="I spent 25 euros at the fitness centre", intent="finance.transaction_add"),
    IntentExample(id=264, text="Paid 12 euros at the restaurant last night", intent="finance.transaction_add"),
    IntentExample(id=265, text="I spent 9.99 on a Netflix subscription", intent="finance.transaction_add"),

    # --- finance.transaction_list ---
    IntentExample(id=97,  text="Show my recent transactions", intent="finance.transaction_list"),
    IntentExample(id=98,  text="What did I spend last week?", intent="finance.transaction_list"),
    IntentExample(id=99,  text="List all expenses this month", intent="finance.transaction_list"),
    IntentExample(id=100, text="Show income transactions", intent="finance.transaction_list"),
    IntentExample(id=101, text="What transactions have I recorded?", intent="finance.transaction_list"),
    IntentExample(id=102, text="Show me all my purchases from this week", intent="finance.transaction_list"),

    # --- finance.spending_report ---
    IntentExample(id=103, text="How much did I spend this month?", intent="finance.spending_report"),
    IntentExample(id=104, text="Give me a spending report", intent="finance.spending_report"),
    IntentExample(id=105, text="What's my total spending for November?", intent="finance.spending_report"),
    IntentExample(id=106, text="Show my expenses breakdown", intent="finance.spending_report"),
    IntentExample(id=107, text="What categories did I spend most on last month?", intent="finance.spending_report"),
    IntentExample(id=108, text="How much have I spent so far this year?", intent="finance.spending_report"),
    IntentExample(id=109, text="Give me a financial overview for last quarter", intent="finance.spending_report"),

    # --- finance.spending_average ---
    IntentExample(id=110, text="What's my average monthly spending?", intent="finance.spending_average"),
    IntentExample(id=111, text="How much do I spend on average per week?", intent="finance.spending_average"),
    IntentExample(id=112, text="Show average spending on food", intent="finance.spending_average"),
    IntentExample(id=113, text="What's my typical grocery bill per month?", intent="finance.spending_average"),
    IntentExample(id=114, text="What do I spend on average on transport?", intent="finance.spending_average"),

    # --- finance.spending_top ---
    IntentExample(id=115, text="What are my top expenses?", intent="finance.spending_top"),
    IntentExample(id=116, text="Where am I spending the most?", intent="finance.spending_top"),
    IntentExample(id=117, text="Show my biggest expense categories", intent="finance.spending_top"),
    IntentExample(id=118, text="What are the top 5 things I spend on?", intent="finance.spending_top"),
    IntentExample(id=119, text="Which merchants do I spend the most at?", intent="finance.spending_top"),

    # --- finance.budget_set ---
    IntentExample(id=120, text="Set a budget of 500 euros for groceries", intent="finance.budget_set"),
    IntentExample(id=121, text="Set my monthly food budget to 300", intent="finance.budget_set"),
    IntentExample(id=122, text="Set a 200 euro transport budget for this month", intent="finance.budget_set"),
    IntentExample(id=123, text="Set up an entertainment budget of 100 per month", intent="finance.budget_set"),
    IntentExample(id=124, text="I want to limit my restaurant spending to 150 a month", intent="finance.budget_set"),

    # --- finance.budget_status ---
    IntentExample(id=125, text="Show my budgets", intent="finance.budget_status"),
    IntentExample(id=126, text="What budgets have I set?", intent="finance.budget_status"),
    IntentExample(id=127, text="List all my spending limits", intent="finance.budget_status"),
    IntentExample(id=128, text="What are my active budgets?", intent="finance.budget_status"),
    IntentExample(id=129, text="Show all budget categories", intent="finance.budget_status"),
    IntentExample(id=130, text="How much budget do I have left?", intent="finance.budget_status"),
    IntentExample(id=131, text="What's remaining in my grocery budget?", intent="finance.budget_status"),
    IntentExample(id=132, text="How much can I still spend this month?", intent="finance.budget_status"),
    IntentExample(id=133, text="Am I over budget on food?", intent="finance.budget_status"),
    IntentExample(id=134, text="How close am I to my entertainment limit?", intent="finance.budget_status"),
    IntentExample(id=135, text="What's left in my transport budget?", intent="finance.budget_status"),

    # --- finance.balance_forecast ---
    IntentExample(id=136, text="What will my balance be at the end of the month?", intent="finance.balance_forecast"),
    IntentExample(id=137, text="Forecast my financial situation for next quarter", intent="finance.balance_forecast"),
    IntentExample(id=138, text="Predict my cash flow for the next 30 days", intent="finance.balance_forecast"),
    IntentExample(id=139, text="How much money will I have left next month?", intent="finance.balance_forecast"),
    IntentExample(id=140, text="Give me a financial projection for the rest of the year", intent="finance.balance_forecast"),

    # --- shopping.add ---
    IntentExample(id=166, text="I want to buy beans", intent="shopping.add"),
    IntentExample(id=167, text="I need to buy eggs", intent="shopping.add"),
    IntentExample(id=168, text="I want to buy coffee at the supermarket", intent="shopping.add"),
    IntentExample(id=169, text="I need to get some bread", intent="shopping.add"),
    IntentExample(id=170, text="I want to buy a new book", intent="shopping.add"),
    IntentExample(id=171, text="Need to pick up vegetables at the market", intent="shopping.add"),
    IntentExample(id=172, text="I want to buy beans at Pingo Doce", intent="shopping.add"),
    IntentExample(id=173, text="Add milk to my shopping list", intent="shopping.add"),
    IntentExample(id=174, text="Put bread on the shopping list", intent="shopping.add"),
    IntentExample(id=175, text="Add 2 bottles of olive oil to groceries", intent="shopping.add"),
    IntentExample(id=176, text="I want to buy detergent", intent="shopping.add"),
    IntentExample(id=177, text="I need to get shampoo at the pharmacy", intent="shopping.add"),

    # --- shopping.list ---
    IntentExample(id=178, text="Show my shopping list", intent="shopping.list"),
    IntentExample(id=179, text="What do I need to buy?", intent="shopping.list"),
    IntentExample(id=180, text="What's on my grocery list?", intent="shopping.list"),

    # --- shopping.complete ---
    IntentExample(id=181, text="I bought milk", intent="shopping.complete"),
    IntentExample(id=182, text="Mark eggs as bought", intent="shopping.complete"),
    IntentExample(id=183, text="I got the bread from the supermarket", intent="shopping.complete"),

    # --- shopping.delete ---
    IntentExample(id=184, text="Remove milk from my shopping list", intent="shopping.delete"),
    IntentExample(id=185, text="Delete eggs from the shopping list", intent="shopping.delete"),
    IntentExample(id=186, text="Take shampoo off the shopping list", intent="shopping.delete"),

    # --- shopping.update ---
    IntentExample(id=187, text="Change the quantity of eggs to 6", intent="shopping.update"),
    IntentExample(id=188, text="Update the milk item to need priority", intent="shopping.update"),
    IntentExample(id=189, text="Change eggs from want to need on my list", intent="shopping.update"),

    # --- wishlist.add ---
    IntentExample(id=190, text="Add Sony headphones to my wishlist", intent="wishlist.add"),
    IntentExample(id=191, text="I'd love to get a new guitar someday", intent="wishlist.add"),
    IntentExample(id=192, text="Put the new iPhone on my wishlist", intent="wishlist.add"),
    IntentExample(id=193, text="Add a standing desk to my wish list", intent="wishlist.add"),

    # --- wishlist.list ---
    IntentExample(id=194, text="Show my wishlist", intent="wishlist.list"),
    IntentExample(id=195, text="What's on my wish list?", intent="wishlist.list"),
    IntentExample(id=196, text="List everything on my wishlist", intent="wishlist.list"),

    # --- wishlist.delete ---
    IntentExample(id=197, text="Remove the headphones from my wishlist", intent="wishlist.delete"),
    IntentExample(id=198, text="Delete the guitar from my wish list", intent="wishlist.delete"),
    IntentExample(id=199, text="Take the iPhone off my wishlist", intent="wishlist.delete"),

    # --- wishlist.promote ---
    IntentExample(id=200, text="I want to actually buy the headphones now", intent="wishlist.promote"),
    IntentExample(id=201, text="Move the guitar from my wishlist to the shopping list", intent="wishlist.promote"),
    IntentExample(id=202, text="Promote the standing desk from wishlist to shopping", intent="wishlist.promote"),

    # --- task.search ---
    IntentExample(id=228, text="Do I have any tasks about the sprint?", intent="task.search"),
    IntentExample(id=229, text="Find tasks related to the deployment", intent="task.search"),
    IntentExample(id=230, text="Do I have anything to do about the API refactor?", intent="task.search"),
    IntentExample(id=231, text="Search my tasks for anything about invoices", intent="task.search"),
    IntentExample(id=232, text="Any tasks related to the client meeting?", intent="task.search"),
    IntentExample(id=233, text="Look up tasks about onboarding", intent="task.search"),

    # --- task.pending ---
    IntentExample(id=234, text="What's pending?", intent="task.pending"),
    IntentExample(id=235, text="What am I behind on?", intent="task.pending"),
    IntentExample(id=236, text="What's overdue?", intent="task.pending"),
    IntentExample(id=237, text="What do I still need to do today?", intent="task.pending"),
    IntentExample(id=238, text="Show me what's due today or late", intent="task.pending"),
    IntentExample(id=239, text="What tasks are past their deadline?", intent="task.pending"),
    IntentExample(id=240, text="What haven't I done yet that was due?", intent="task.pending"),

    # --- assistant.focus ---
    IntentExample(id=241, text="What should I work on right now?", intent="assistant.focus"),
    IntentExample(id=242, text="What's my next focus?", intent="assistant.focus"),
    IntentExample(id=243, text="What should I tackle next?", intent="assistant.focus"),
    IntentExample(id=244, text="Help me decide what to do now", intent="assistant.focus"),
    IntentExample(id=245, text="What's the most important thing I should be doing?", intent="assistant.focus"),
    IntentExample(id=246, text="Give me a focus suggestion", intent="assistant.focus"),

    # --- weather.current ---
    IntentExample(id=247, text="Check the weather for me today", intent="weather.current"),
    IntentExample(id=248, text="How is the weather in {city} today?", intent="weather.current"),
    IntentExample(id=249, text="Will it rain in {city} tomorrow?", intent="weather.current"),
    IntentExample(id=250, text="What's the forecast for {city}?", intent="weather.current"),
    IntentExample(id=251, text="Do I need an umbrella today?", intent="weather.current"),
    IntentExample(id=252, text="How cold is it in {city} right now?", intent="weather.current"),
    IntentExample(id=253, text="What's the weather in {city} this weekend?", intent="weather.current"),
    IntentExample(id=266, text="What's the weather forecast for tomorrow in {city}?", intent="weather.current"),
    IntentExample(id=267, text="How is the weather tomorrow in {city}?", intent="weather.current"),
    IntentExample(id=268, text="What's the weather like tomorrow in {city}?", intent="weather.current"),
    IntentExample(id=269, text="Will it be sunny tomorrow in {city}?", intent="weather.current"),
    IntentExample(id=270, text="What's the forecast for tomorrow in {city}?", intent="weather.current"),
    IntentExample(id=271, text="Tell me the weather forecast for {city} tomorrow", intent="weather.current"),
    IntentExample(id=272, text="Is it going to rain tomorrow in {city}?", intent="weather.current"),
    IntentExample(id=273, text="What's the temperature tomorrow in {city}?", intent="weather.current"),
    IntentExample(id=274, text="How will the weather be tomorrow?", intent="weather.current"),
    IntentExample(id=275, text="Give me the weather forecast for next week in {city}", intent="weather.current"),

    # --- reminder.set ---
    IntentExample(id=254, text="Remind me to take my pills in 30 minutes", intent="reminder.set"),
    IntentExample(id=255, text="Set a reminder to call mom at 3pm", intent="reminder.set"),
    IntentExample(id=256, text="Alert me about the standup in 2 hours", intent="reminder.set"),
    IntentExample(id=257, text="Remind me to check the oven in 20 minutes", intent="reminder.set"),
    IntentExample(id=258, text="Ping me about the client call at 15:00", intent="reminder.set"),
    IntentExample(id=259, text="Set an alert for the meeting in 45 minutes", intent="reminder.set"),
    IntentExample(id=260, text="Remind me about the invoice deadline at 5pm", intent="reminder.set"),

    # --- cs.context ---
    IntentExample(id=282, text="Load my CS practice context", intent="cs.context"),
    IntentExample(id=283, text="Let's work on CS today", intent="cs.context"),
    IntentExample(id=284, text="Help me study for coding interviews", intent="cs.context"),
    IntentExample(id=285, text="Pull up my weak spots in competitive programming", intent="cs.context"),
    IntentExample(id=286, text="I want to practice algorithms, what should I focus on?", intent="cs.context"),
    IntentExample(id=287, text="Get my coding practice stats ready for this chat", intent="cs.context"),

    # --- recall.search ---
    IntentExample(id=216, text="What did I say about the deployment?", intent="recall.search"),
    IntentExample(id=217, text="Do you remember what I noted about the API migration?", intent="recall.search"),
    IntentExample(id=218, text="What do I have about the budget meeting?", intent="recall.search"),
    IntentExample(id=219, text="Check my notes on the authentication refactor", intent="recall.search"),
    IntentExample(id=220, text="What did I tell you about the database setup?", intent="recall.search"),
    IntentExample(id=221, text="Recall what I wrote about the Portugal trip", intent="recall.search"),
    IntentExample(id=222, text="Find anything I have about the new onboarding flow", intent="recall.search"),
    IntentExample(id=223, text="What have I noted about the freelance project?", intent="recall.search"),
    IntentExample(id=224, text="Do I have anything saved about the gym routine?", intent="recall.search"),
    IntentExample(id=225, text="What did I mention about the book recommendations?", intent="recall.search"),
    IntentExample(id=226, text="Pull up what I know about the n8n workflows", intent="recall.search"),
    IntentExample(id=227, text="Look up my notes on SQLAlchemy async sessions", intent="recall.search"),

    # --- metric.start ---
    IntentExample(id=289, text="Start timing my commute to work by bus", intent="metric.start"),
    IntentExample(id=290, text="I'm leaving for the office now, taking the metro", intent="metric.start"),
    IntentExample(id=291, text="Start the commute timer, going by car", intent="metric.start"),
    IntentExample(id=292, text="Begin tracking my trip to work", intent="metric.start"),
    IntentExample(id=293, text="Starting my commute home by bus", intent="metric.start"),
    IntentExample(id=294, text="Start measuring how long the walk to the gym takes", intent="metric.start"),
    IntentExample(id=295, text="I'm heading to work now, start the clock", intent="metric.start"),
    IntentExample(id=296, text="Start a timer for my commute", intent="metric.start"),

    # --- metric.stop ---
    IntentExample(id=297, text="Stop the commute timer", intent="metric.stop"),
    IntentExample(id=298, text="I've arrived at the office", intent="metric.stop"),
    IntentExample(id=299, text="I just got to work, stop timing", intent="metric.stop"),
    IntentExample(id=300, text="End my commute", intent="metric.stop"),
    IntentExample(id=301, text="Stop tracking the trip, I arrived 5 minutes ago", intent="metric.stop"),
    IntentExample(id=302, text="I'm home, stop the timer", intent="metric.stop"),
    IntentExample(id=303, text="Finish the measurement, I'm here", intent="metric.stop"),
    IntentExample(id=304, text="Stop the clock on my commute", intent="metric.stop"),

    # --- metric.log ---
    IntentExample(id=305, text="Log that I slept 7.5 hours", intent="metric.log"),
    IntentExample(id=306, text="Record a coffee", intent="metric.log"),
    IntentExample(id=307, text="Log my weight, 78.4 kilos", intent="metric.log"),
    IntentExample(id=308, text="Track that I drank a glass of water", intent="metric.log"),
    IntentExample(id=309, text="Add a measurement: slept 6 hours", intent="metric.log"),
    IntentExample(id=310, text="I just had another coffee, count it", intent="metric.log"),
    IntentExample(id=311, text="Log 10000 steps for today", intent="metric.log"),
    IntentExample(id=312, text="Note down that I took a break", intent="metric.log"),

    # --- metric.open ---
    IntentExample(id=313, text="Do I have any timer running?", intent="metric.open"),
    IntentExample(id=314, text="What am I timing right now?", intent="metric.open"),
    IntentExample(id=315, text="Is my commute timer still running?", intent="metric.open"),
    IntentExample(id=316, text="Show my running timers", intent="metric.open"),

    # --- travel_trip.list ---
    IntentExample(id=320, text="What trips do I have coming up?", intent="travel_trip.list"),
    IntentExample(id=321, text="Show my upcoming trips", intent="travel_trip.list"),
    IntentExample(id=322, text="When is my next trip?", intent="travel_trip.list"),
    IntentExample(id=323, text="List the trips I have planned", intent="travel_trip.list"),
    IntentExample(id=324, text="Which trips have I taken before?", intent="travel_trip.list"),
    IntentExample(id=325, text="Am I travelling anywhere soon?", intent="travel_trip.list"),

    # --- travel_trip.get ---
    IntentExample(id=326, text="Show me my trip to {city}", intent="travel_trip.get"),
    IntentExample(id=327, text="What's the plan for the {city} trip?", intent="travel_trip.get"),
    IntentExample(id=328, text="Give me the details of my December trip", intent="travel_trip.get"),
    IntentExample(id=329, text="What flights and hotels do I have booked for the {city} trip?", intent="travel_trip.get"),
    IntentExample(id=330, text="When do I need to leave for the airport on my next trip?", intent="travel_trip.get"),
    IntentExample(id=331, text="What's the itinerary for my holiday?", intent="travel_trip.get"),

    # --- place.add ---
    IntentExample(id=332, text="Add the pharmacy near school", intent="place.add"),
    IntentExample(id=333, text="Save the supermarket next to the office as a place", intent="place.add"),
    IntentExample(id=334, text="Add a new place: the bakery on my street", intent="place.add"),
    IntentExample(id=335, text="Remember the gym I go to, it opens at 7", intent="place.add"),
    IntentExample(id=336, text="Add the market near home, open Saturdays 8 to 13", intent="place.add"),
    IntentExample(id=337, text="New place: the hardware store by the station", intent="place.add"),

    # --- place.list ---
    IntentExample(id=338, text="Which shops do I have saved?", intent="place.list"),
    IntentExample(id=339, text="Show my places", intent="place.list"),
    IntentExample(id=340, text="Where can I buy groceries near me?", intent="place.list"),
    IntentExample(id=341, text="Is the pharmacy open today?", intent="place.list"),
    IntentExample(id=342, text="List my frequent places", intent="place.list"),
    IntentExample(id=343, text="Which supermarkets are open now?", intent="place.list"),
    IntentExample(id=344, text="Which restaurants have I been to?", intent="place.list"),
    IntentExample(id=345, text="List the places I've graded", intent="place.list"),

    # --- place.grade ---
    IntentExample(id=346, text="Give {place} a 4", intent="place.grade"),
    IntentExample(id=347, text="The sushi place was great, 5 out of 5", intent="place.grade"),
    IntentExample(id=348, text="Rate the bakery on my street 3 stars", intent="place.grade"),
    IntentExample(id=349, text="We had dinner at {place} yesterday, I'd give it a 4", intent="place.grade"),
    IntentExample(id=350, text="Grade the new burger place 2, too greasy", intent="place.grade"),
    IntentExample(id=351, text="I liked the museum we went to on Saturday, 4 stars", intent="place.grade"),

    # --- finance.spending_tags ---
    IntentExample(id=352, text="What are my top spending tags this month?", intent="finance.spending_tags"),
    IntentExample(id=353, text="Which tags do I spend the most on?", intent="finance.spending_tags"),
    IntentExample(id=354, text="Break down my spending by tag", intent="finance.spending_tags"),
    IntentExample(id=355, text="Which tags usually go together on my expenses?", intent="finance.spending_tags"),
    IntentExample(id=356, text="What other tags show up on my travel spending?", intent="finance.spending_tags"),
    IntentExample(id=357, text="How much did I spend per tag this year?", intent="finance.spending_tags"),

    # --- study.log ---
    IntentExample(id=358, text="Practised the spider exercise for 15 minutes, it felt good", intent="study.log"),
    IntentExample(id=359, text="I did my scales drill today, 10 minutes, hard", intent="study.log"),
    IntentExample(id=360, text="Log my recursion practice, 30 minutes, went well", intent="study.log"),
    IntentExample(id=361, text="Just finished the picking warm-up at 95 bpm", intent="study.log"),
    IntentExample(id=362, text="Done with today's chord changes drill, easy", intent="study.log"),
    IntentExample(id=363, text="Practice log: system design reading, 20 minutes", intent="study.log"),

    # --- study.today ---
    IntentExample(id=364, text="What should I practise today?", intent="study.today"),
    IntentExample(id=365, text="What's on my practice list for today?", intent="study.today"),
    IntentExample(id=366, text="Show today's study session", intent="study.today"),
    IntentExample(id=367, text="What do I need to practise?", intent="study.today"),
    IntentExample(id=368, text="How is my study week going, how many minutes left?", intent="study.budget"),
    IntentExample(id=369, text="How much have I practised this week?", intent="study.budget"),
    IntentExample(id=373, text="How many study minutes have I logged this week?", intent="study.budget"),

    # --- study.skip ---
    IntentExample(id=370, text="Skip the spider drill today", intent="study.skip"),
    IntentExample(id=371, text="Not practising the scales today, skip it", intent="study.skip"),
    IntentExample(id=372, text="Postpone my recursion practice until tomorrow", intent="study.skip"),

    # --- unknown ---
    IntentExample(id=141, text="What's the weather like today?", intent="weather.current"),
    IntentExample(id=142, text="Tell me a joke", intent="unknown"),
    IntentExample(id=143, text="How is the stock market doing?", intent="unknown"),
    IntentExample(id=144, text="What time is it in {city}?", intent="unknown"),
    IntentExample(id=145, text="Translate hello to French", intent="unknown"),
    IntentExample(id=146, text="Who won the football match last night?", intent="unknown"),
    IntentExample(id=147, text="What's the capital of Brazil?", intent="unknown"),
    IntentExample(id=148, text="Play some music", intent="unknown"),
    IntentExample(id=149, text="Write a poem about autumn", intent="unknown"),
    IntentExample(id=150, text="How tall is Mount Everest?", intent="unknown"),
    IntentExample(id=151, text="Give me a recipe for pasta carbonara", intent="unknown"),
    IntentExample(id=152, text="What's the latest news?", intent="unknown"),

    # --- contacts ---
    IntentExample(id=376, text="When was {person} born?", intent="contact.birthday"),
    IntentExample(id=377, text="Когда день рождения у {person}?", intent="contact.birthday"),
    IntentExample(id=378, text="What date is my mom's birthday?", intent="contact.birthday"),
    IntentExample(id=379, text="How old is {person} turning?", intent="contact.birthday"),
    IntentExample(id=380, text="Who has a birthday today?", intent="contact.birthdays"),
    IntentExample(id=381, text="Whose birthday is it tomorrow?", intent="contact.birthdays"),
    IntentExample(id=382, text="Any birthdays this week?", intent="contact.birthdays"),
    IntentExample(id=383, text="Which friends have birthdays this month?", intent="contact.birthdays"),
    IntentExample(id=384, text="Is anyone celebrating a birthday today?", intent="contact.birthdays"),
    IntentExample(id=385, text="What's {person}'s phone number?", intent="contact.search"),
    IntentExample(id=386, text="Give me {person}'s number", intent="contact.search"),
    IntentExample(id=387, text="What is Taylor's telephone?", intent="contact.search"),
    IntentExample(id=388, text="Find the contact for {person}", intent="contact.search"),
    IntentExample(id=389, text="List my friends", intent="contact.list"),
    IntentExample(id=390, text="Who is in my family?", intent="contact.list"),
    IntentExample(id=391, text="Show me my relatives", intent="contact.list"),
    IntentExample(id=392, text="List all my friends' contacts", intent="contact.list"),
    IntentExample(id=431, text="Who are my close friends?", intent="contact.list"),
    IntentExample(id=432, text="Show me the kids in my contacts", intent="contact.list"),
    IntentExample(id=433, text="Any kids' birthdays this month?", intent="contact.birthdays"),
    IntentExample(id=434, text="Which close friends have birthdays this week?", intent="contact.birthdays"),
    IntentExample(id=393, text="Remind me to congratulate {person} on her birthday", intent="task.add"),
    IntentExample(id=394, text="What did I note about {person}?", intent="recall.search"),
    IntentExample(id=395, text="What do I know about {person}?", intent="recall.search"),
    IntentExample(id=397, text="Call {person} on Friday", intent="task.add"),
    IntentExample(id=398, text="Who am I meeting on Thursday?", intent="event.list"),
    IntentExample(id=399, text="Who do I have a meeting with today?", intent="event.list"),
    IntentExample(id=401, text="When is {person} birthday", intent="contact.birthday"),
    IntentExample(id=402, text="What's the number of {person}?", intent="contact.search"),
    IntentExample(id=403, text="I need {person}'s phone number", intent="contact.search"),
    IntentExample(id=404, text="What did I write about {person}?", intent="recall.search"),
    IntentExample(id=405, text="What have I noted about {person}?", intent="recall.search"),
    IntentExample(id=406, text="Remind me to call {person} next week", intent="task.add"),
    IntentExample(id=407, text="Remind me to phone {person} on Friday", intent="task.add"),
    IntentExample(id=408, text="Send {person} a message tomorrow", intent="task.add"),
    IntentExample(id=409, text="When is {person}'s birthday?", intent="contact.birthday"),
    IntentExample(id=412, text="When is my sister's birthday?", intent="contact.birthday"),
    IntentExample(id=413, text="What day is {person}'s birthday?", intent="contact.birthday"),
    IntentExample(id=414, text="When does {person} turn another year older?", intent="contact.birthday"),
    IntentExample(id=415, text="When is {person}'s birthday", intent="contact.birthday"),
    IntentExample(id=416, text="When is Odette's birthday?", intent="contact.birthday"),
    IntentExample(id=417, text="When is Tobias's birthday?", intent="contact.birthday"),
    IntentExample(id=418, text="When is Anouk's birthday?", intent="contact.birthday"),
    IntentExample(id=419, text="When is Soraya's birthday?", intent="contact.birthday"),
    IntentExample(id=421, text="Do you know when {person}'s birthday is?", intent="contact.birthday"),
    IntentExample(id=422, text="What is {person}'s birthday?", intent="contact.birthday"),
    # --- favourite (culture: artists, works, venues the user likes) ---
    IntentExample(id=435, text="Add Radiohead to my favourites", intent="favourite.add"),
    IntentExample(id=436, text="Add Dulce Pontes to my favourite artists", intent="favourite.add"),
    IntentExample(id=437, text="I love Arcade Fire, save them as a favourite band", intent="favourite.add"),
    IntentExample(id=438, text="Save Carmen as one of my favourite operas", intent="favourite.add"),
    IntentExample(id=439, text="I don't want to see stand-up by that company again, mark it as avoid", intent="favourite.add"),
    IntentExample(id=440, text="Add Wes Anderson to my favourite directors", intent="favourite.add"),
    IntentExample(id=441, text="Show me my favourite artists", intent="favourite.list"),
    IntentExample(id=442, text="What are my favourites?", intent="favourite.list"),
    IntentExample(id=443, text="List my favourite bands", intent="favourite.list"),
    IntentExample(id=444, text="Which composers are on my favourites list?", intent="favourite.list"),
    # --- show (culture: concerts, stage and cinema found or booked) ---
    IntentExample(id=445, text="What concerts do I have tickets for?", intent="show.list"),
    IntentExample(id=446, text="Which shows have I booked?", intent="show.list"),
    IntentExample(id=447, text="Show me the concerts I'm interested in", intent="show.list"),
    IntentExample(id=448, text="Any new theatre suggestions for me?", intent="show.list"),
    IntentExample(id=449, text="What operas are on my list to see?", intent="show.list"),
    IntentExample(id=450, text="How much is left in my events budget?", intent="show.budget"),
    IntentExample(id=451, text="What have I spent on tickets for shows this year?", intent="show.budget"),
    IntentExample(id=452, text="Can I afford more concert tickets this year?", intent="show.budget"),
]
