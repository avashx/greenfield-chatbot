from agent import claims_booking, leaks_instructions


def test_replies_that_copy_the_prompt_are_caught():
    # Both were real replies from the backup model while testing.
    assert leaks_instructions("Politely decline anything unrelated to Greenfield Motors' service department."
                              "I'm sorry, I can only help with the service department.")
    assert leaks_instructions("Response strategy: suggest they call. I don't know whether we service EVs.")


def test_normal_replies_pass():
    assert not leaks_instructions("I don't know whether we service electric cars. Please call 080-1234-5678.")
    assert not leaks_instructions("A tyre rotation is ₹1,200.")


def test_false_booking_claims_are_caught():
    # A real reply from testing: nothing had been booked yet.
    assert claims_booking("Great, that is booked for Monday 11 January 2027 at 9:00 AM for an oil change.")
    assert claims_booking("You're all set for Tuesday!")
    assert claims_booking("Your appointment has been confirmed.")


def test_talking_about_taken_slots_is_fine():
    assert not claims_booking("Monday 11 January at 11:00 AM is already booked. We have 9:00 AM or 3:00 PM.")
    assert not claims_booking("That slot was just booked by someone else.")
    assert not claims_booking("Shall I book this? Please reply yes to confirm.")
