"""Every kind of trouble the watch knows: how urgent it is, who hears first, what they do, and what proves it is over.

One table, so that a rule can be read, argued with and changed in one place. The words in it go to people on site, so they
are plain, they say one thing to do, and they never say that it is safe to reach in, reset or restart.

level     danger  somebody may be hurt: everybody, at once, whatever the hour
          now     work has stopped or is going wrong, and a person could change that before it stops mattering
          today   real, but nothing is lost by waiting for the next working hour
          record  nothing to do; it is in the shift's record
first     who hears first: operator, floor (somebody on site), facility (power, keys, network), orders, engineer
lasts     (seconds, looks): how long and how many times in a row it must be seen before it counts. One look is never enough
          for anything short of danger, because one bad picture or one lost packet is not trouble.
hold      work finished since the last good evidence is held until somebody or something settles it
hands     the least a pair of hands must be allowed to do to put it right (incidents.HANDS), "nobody" when none are needed
remote    can it be put right from afar without touching the cell
needs     what must be shown, newer than the fix, before work counts again. By reason, where the reason decides it.
release   who says work may count again: "station" when the evidence is enough, "person" when it is not
alike     what looks the same from outside: the agent's list of other causes to rule out
"""
LEVELS = ("danger", "now", "today", "record")

# What can be shown. Station works out every one it can from files newer than the fix; a person says the rest.
CHECKS = {
    "fresh picture": "two new and different pictures from that camera, neither dark, blocked nor blurred",
    "same view": "two new pictures that match the approved view, or a new view approved by a person",
    "robot answers": "fresh readings from the robot for 90 seconds, with no fault in them",
    "running again": "the robot's own software says it is working, or a new attempt has begun",
    "next unit good": "one unit finished after the fix came out right",
    "arm check": "the arm goes where it is told, with the operator watching",
    "rehearsal": "one unit done for real and checked",
    "bad case": "the deliberately bad case, tried again and caught",
    "source reads": "the file or feed can be read again",
    "cause written down": "why it happened, and how that is known",
    "area checked": "a person at the cell looked and says nobody and nothing is where it should not be",
    "versions written down": "what changed, from which version to which",
    "back online": "this computer reaches the internet again",
    "stock is there": "a person or a picture shows there is work to do and room to put it",
    "agent answers": "the agent passed its own small test",
    "person answered": "that person answered a test alert",
    "records agree": "the site's record and Station's answers were compared and the differences settled",
    "looked after": "whoever is responsible for the place says it is over",
    "review clear": "the camera review of this station has nothing open and its measurements are fresh",
}

STEADY = "Leave the cell alone until the operator has answered."
STOPPED = "Do not reach in, pull anything out or press start, even if it looks still. It can move by itself."
RESET = "Do not clear the stop to see whether it happens again. The reason comes first."


def _kind(title, level, first, lasts, hands, needs, do, dont=STEADY, hold=False, remote=False, release="station", alike=()):
    return dict(title=title, level=level, first=first, lasts=lasts, hands=hands, needs=needs, do=do, dont=dont, hold=hold,
                remote=remote, release=release, alike=tuple(alike))


KINDS = {
    # ---- cameras: Station can see these for itself
    "camera_review": _kind(
        "The camera review found something", "now", "operator", (0, 1), "look", ("review clear",),
        "Open Camera review in the Station app, or run ./fullshift cameras check, and follow the steps it shows.",
        "Do not restart because the picture looks right again. The review decides, from new measurements.", remote=True,
        alike=("the program that writes the camera measurements stopped", "the robot was paused for another reason")),
    "camera_missing": _kind(
        "A camera gives no picture", "now", "operator", (120, 2), "plug", ("fresh picture",),
        "Look at the cable, the plug and the power of that camera. If it hangs inside the robot's space, stop the cell the usual way first.",
        "Do not unplug anything else to try it.", hold=True, remote=True,
        alike=("the computer or its USB hub lost power", "the robot's software is using the camera", "the network is down")),
    "camera_frozen": _kind(
        "A camera is stuck on one picture", "now", "operator", (120, 3), "plug", ("fresh picture",),
        "The picture has not changed although time has. Restart that camera or the program that saves its pictures.", hold=True, remote=True,
        alike=("nothing in view really moved", "the saving program stopped, not the camera", "the disk is full")),
    "camera_dark": _kind(
        "A camera sees only dark", "now", "floor", (120, 2), "look", ("fresh picture",),
        "Are the lights on over the cell? If they are, look from outside whether something covers the camera.", hold=True,
        alike=("the lights were switched off for the night", "the lens is covered", "the camera is failing")),
    "lights_out": _kind(
        "The lights over the cell are off", "now", "floor", (120, 2), "look", ("fresh picture",),
        "Every camera went dark at once. Please switch the lights over the cell on, from outside the line.", STOPPED, hold=True,
        alike=("the power went too", "a timer switched them off for the night")),
    "camera_blurred": _kind(
        "A camera's picture has gone soft", "today", "operator", (600, 3), "wipe", ("fresh picture",),
        "The lens is probably dirty or has been touched. With the cell stopped the usual way, wipe it with a dry lens cloth.",
        "Do not clean it while the robot can move: a cleared view can set a waiting robot going.",
        alike=("steam, dust or frost in the air", "the focus ring was turned", "a dirty cover in front of the lens")),
    "camera_blocked": _kind(
        "Something is in front of a camera", "now", "floor", (180, 3), "look", ("fresh picture",),
        "Look from outside: what is in front of the camera? If it can be moved from outside the robot's space, move it.", hold=True,
        alike=("the arm stopped in front of it", "somebody is standing there", "goods stacked too high")),
    "camera_moved": _kind(
        "A camera is no longer where it was approved", "now", "operator", (60, 2), "move camera",
        ("same view", "next unit good"),
        "Stop the cell the usual way. Put the camera back to its marks, or approve the new view, then tighten the mount.",
        "Do not only correct the numbers in software: the mount that slipped will slip again.", hold=True, release="person",
        alike=("the bench or the robot's base moved, not the camera", "the wrong camera is on this input", "large goods changed the scene")),
    "camera_drifting": _kind(
        "A camera is slowly moving", "today", "operator", (7200, 2), "move camera", ("same view",),
        "It is still inside its limit, but it has crept the same way for hours. At the next break, stop the cell the usual way and tighten the mount.",
        alike=("the bench settles under load", "heat moves the bracket during the day")),
    "camera_swapped": _kind(
        "Two cameras have changed places", "now", "operator", (60, 2), "plug", ("same view",),
        "Each camera shows what the other should. Swap the plugs back, or their names in the settings.", hold=True, remote=True,
        alike=("the computer numbered them in another order after a restart",)),

    # ---- the robot, as its own controller tells it
    "robot_stopped": _kind(
        "The robot has stopped with a fault", "now", "operator", (20, 2), "reset",
        {None: ("robot answers", "cause written down", "next unit good"),
         "protective_stop": ("cause written down", "area checked", "robot answers", "next unit good"),
         "emergency_stop": ("cause written down", "area checked", "robot answers", "next unit good"),
         "safety_fault": ("cause written down", "area checked", "robot answers", "arm check", "next unit good"),
         "hardware": ("cause written down", "area checked", "robot answers", "arm check", "rehearsal")},
        "Look from outside the robot's space. What is it holding, is anything stuck, is anybody near it? Send a photo.", STOPPED + " " + RESET,
        hold=True, release="person",
        alike=("a person pressed the stop button on purpose", "an item jammed the gripper", "the arm touched something", "a joint is failing")),
    "robot_silent": _kind(
        "The robot's controller has gone quiet", "now", "operator", (90, 3), "plug", ("robot answers",),
        "Is the controller on? Is its network cable in, at both ends?", hold=False, remote=True,
        alike=("only the feed stopped and the robot works on", "the network is down", "the controller is restarting")),
    "robot_by_hand": _kind(
        "Somebody has the robot in manual", "record", "operator", (300, 5), "nobody", ("robot answers",),
        "Somebody is teaching or moving it by hand. Nothing it makes now counts as work.", STOPPED, hold=True,
        alike=("left in manual after a repair",)),
    "wrong_program": _kind(
        "The robot runs something other than the agreed program", "now", "operator", (60, 2), "nobody", ("versions written down", "rehearsal"),
        "Check which program and version is loaded, and who changed it.", hold=True, remote=True, release="person"),

    # ---- the work itself
    "failing_run": _kind(
        "Several units in a row went wrong", "now", "operator", (1, 2), "look", ("cause written down", "next unit good"),
        "Look at the last three pictures. Is it the goods, the grip or the place? Think about stopping it until you know.",
        hold=False, remote=True, release="person",
        alike=("a new or different item", "the gripper is worn or dirty", "a camera moved", "the answers are wrong, not the work")),
    "success_falling": _kind(
        "It fails more often than it used to", "today", "operator", (3600, 2), "look", ("cause written down",),
        "Compare the failures of the last hours with the week before. What do they have in common?", remote=True,
        alike=("harder goods today", "new software or a new policy", "a tool wearing out", "light changing with the hour")),
    "slower_than_usual": _kind(
        "It works more slowly than usual", "today", "operator", (3600, 2), "look", ("cause written down",),
        "Is it retrying, waiting for goods, or waiting for its own AI to answer?", remote=True,
        alike=("goods arrive late", "the network or the AI service is slow", "it needs more tries per unit")),
    "attempt_stuck": _kind(
        "One attempt has been going on far too long", "now", "operator", (60, 2), "look", ("running again",),
        "Look from outside. Is it still moving, trying the same thing again, or holding something it cannot put down?", STOPPED, remote=True,
        alike=("a long but normal unit", "the program waits for a person to confirm", "the recorder missed the end")),
    "no_work_done": _kind(
        "It says it is working, but nothing gets finished", "now", "operator", (300, 2), "look", ("running again", "next unit good"),
        "Look from outside: does it have goods, and room to put them?", STOPPED, remote=True,
        alike=("no goods arrive", "the output is full", "the recorder stopped", "it retries without end")),
    "slow_answer": _kind(
        "The robot's AI or its network answers too slowly", "today", "operator", (300, 3), "nobody", ("source reads",),
        "Check the AI service's status, the network and the computer's load.", remote=True,
        alike=("the service is down for everybody", "somebody else uses the same line", "the computer is too hot or too busy")),
    "changed": _kind(
        "Something about the station was changed", "today", "operator", (0, 1), "nobody",
        ("versions written down", "rehearsal", "bad case"),
        "Write down what changed, from what to what, and why. Then rehearse once and try the bad case again before counting on it.",
        hold=True, release="person", remote=True,
        alike=("an automatic update nobody asked for", "a repair", "somebody trying something")),

    # ---- told by a person, or by an agent looking at pictures
    "someone_hurt": _kind(
        "Somebody is hurt", "danger", "floor", (0, 1), "look", ("looked after", "cause written down", "area checked"),
        "Press the red stop button and call the emergency number now. Stay with them. Everything else can wait.",
        "Do not move the arm to free somebody unless you have been shown how.", hold=True, release="person"),
    "person_in_area": _kind(
        "Somebody is where the robot can reach them", "danger", "floor", (0, 1), "look", ("area checked", "cause written down"),
        "If you are there, press the red stop button. Ask them to step back.", STOPPED, hold=True, release="person",
        alike=("the operator is loading it with the robot stopped",)),
    "smoke_or_fire": _kind(
        "Smoke, fire or a burning smell", "danger", "floor", (0, 1), "look", ("looked after", "cause written down", "arm check", "rehearsal"),
        "Follow the site's fire plan and call the emergency number. Cut the cell's power only if you can do it from a safe place.",
        "Do not open the control cabinet.", hold=True, release="person", alike=("steam", "dust in the light")),
    "collision": _kind(
        "The arm hit something", "now", "operator", (0, 1), "repair",
        ("cause written down", "area checked", "robot answers", "arm check", "rehearsal"),
        "Leave everything as it is and take photos from outside. The operator decides what happens next.", STOPPED + " " + RESET,
        hold=True, release="person", alike=("a normal soft contact", "goods fell against it")),
    "jam": _kind(
        "Something is stuck", "now", "operator", (0, 1), "clear", ("area checked", "running again", "next unit good"),
        "Take a photo from outside. Clearing it is for whoever is trained on this cell, with the cell stopped the usual way.", STOPPED,
        release="person", alike=("the gripper has not let go", "the output is full")),
    "dropped_item": _kind(
        "Something fell", "now", "floor", (0, 1), "look", ("area checked", "running again"),
        "Say where it lies. If it is outside the marked line, pick it up and put it aside for checking.", STOPPED, release="person"),
    "damaged_goods": _kind(
        "Goods were damaged", "now", "operator", (0, 1), "look", ("cause written down", "next unit good"),
        "Put the damaged units aside, photograph them, and look at the units before and after them too.", hold=True, release="person",
        alike=("they arrived damaged", "the grip is too strong", "the place is too low")),
    "spill": _kind(
        "Something was spilled", "now", "floor", (0, 1), "clear", ("area checked", "fresh picture"),
        "Stop the cell the usual way. Keep people off the wet floor and clean it by the site's rules.", STOPPED, hold=True, release="person"),
    "tool_worn": _kind(
        "The gripper or tool is worn or loose", "today", "operator", (0, 1), "repair", ("versions written down", "arm check", "rehearsal", "bad case"),
        "Stop the cell the usual way and change the worn part. A different tool is a change: rehearse and try the bad case again.", hold=False, release="person",
        alike=("a new kind of item", "low air pressure", "a dirty suction cup")),
    "wrong_items": _kind(
        "The goods are not what the job says", "now", "orders", (0, 1), "look", ("stock is there", "rehearsal"),
        "Send a photo of the goods and their label. Who can say whether this is the right stock?", hold=True, release="person",
        alike=("new packaging of the same item", "labels printed today that have not stuck yet")),
    "out_of_supplies": _kind(
        "It has nothing to work on", "now", "floor", (0, 1), "look", ("stock is there", "running again"),
        "Please bring the next goods to the marked place, from outside the line.", STOPPED,
        alike=("goods are there but it cannot see them", "no orders today")),
    "output_full": _kind(
        "There is no room for finished work", "now", "floor", (0, 1), "look", ("stock is there", "running again"),
        "Please take the full bin or pallet away and put an empty one on the marked place.", STOPPED),
    "theft_or_tampering": _kind(
        "Somebody took or changed something they should not have", "now", "facility", (0, 1), "look", ("looked after", "arm check", "rehearsal"),
        "Tell whoever looks after the building. Keep the pictures. Nothing here says who it was.", hold=True, release="person"),
    "noise_or_smell": _kind(
        "It sounds or smells wrong", "now", "operator", (0, 1), "repair", ("cause written down", "arm check"),
        "If it smells burnt, stop it now and report smoke_or_fire. Otherwise think about stopping it until somebody has looked. Say what it "
        "sounds like, and when in its movement.", STOPPED, release="person"),
    "hazard_broken": _kind(
        "Something dangerous is leaking or broken", "danger", "floor", (0, 1), "look", ("looked after", "cause written down", "area checked"),
        "Keep everybody away and follow the label and the site's own plan. Call the emergency number if anybody feels ill.",
        "Do not pick it up, wipe it or start the robot.", hold=True, release="person", alike=("a harmless item with a strong smell",)),
    "moved_by_nobody": _kind(
        "The robot moved or restarted and nobody knows who did it", "danger", "operator", (0, 1), "reset",
        ("cause written down", "area checked", "arm check", "rehearsal"),
        "Keep clear and press the red stop button. Then find out what sent the command: a person, a schedule or another program.", STOPPED,
        hold=True, release="person", alike=("the site's own staff restarted it", "it was waiting for goods and they arrived", "an update restarted it")),
    "bench_moved": _kind(
        "The bench, the robot's base or a bin has moved", "now", "operator", (60, 2), "move camera",
        ("same view", "arm check", "next unit good"),
        "Put it back on its floor marks with the cell stopped the usual way. If there are no marks, make them now.", STOPPED, hold=True, release="person",
        alike=("only a camera moved: then just one view changed", "a vehicle or cart hit it: look for damage and cut cables")),
    "same_stop_again": _kind(
        "The same stop keeps coming back", "today", "engineer", (0, 1), "nobody", ("cause written down",),
        "A robot that protects itself every day is telling you something. Its program or its load needs a proper look, not another reset.",
        RESET, remote=True, release="person", alike=("one heavy or odd item", "a cold start", "a joint wearing out")),
    "restarted_by_someone": _kind(
        "Somebody cleared a stop and started it again without a word", "today", "operator", (0, 1), "nobody", ("cause written down", "next unit good"),
        "Ask kindly who did it and what they saw. They were probably helping. Agree what they may do next time.",
        "Do not name anybody from a picture.", hold=True, remote=True, alike=("the robot recovered by itself",)),
    "waiting_for_person": _kind(
        "The robot is waiting for a person to answer it", "now", "operator", (60, 2), "nobody", ("running again",),
        "Its own screen or program is asking something. Read the question before you answer it.", STOPPED, remote=True,
        alike=("it waits for goods", "it is stuck")),
    "done_but_not": _kind(
        "The robot said done and it was not", "now", "operator", (0, 1), "look", ("cause written down", "next unit good"),
        "Find that unit before it leaves the site. Then look at the ones before and after it.", hold=True, release="person",
        alike=("the picture was taken too early", "somebody moved it afterwards")),
    "wrong_count": _kind(
        "A finished unit has too many, too few or the wrong things in it", "now", "operator", (0, 1), "look", ("cause written down", "next unit good"),
        "Stop that unit before it ships, and check the ones around it. Tell whoever owns the orders.", hold=True, release="person",
        alike=("two thin items picked as one", "one hides another in the picture")),
    "label_missing": _kind(
        "A label is missing or cannot be read", "now", "floor", (0, 1), "look", ("stock is there", "next unit good"),
        "Is the printer on, and does it have labels? Put the units without a good label aside.", alike=("the scanner is dirty", "the label came off in the grip")),
    "job_changed": _kind(
        "The site changed what it wants", "today", "operator", (0, 1), "nobody", ("versions written down", "rehearsal"),
        "Get the new rule in writing from the site, change the job file, and rehearse it.", hold=False, remote=True, release="person"),
    "by_hand_units": _kind(
        "Somebody is finishing units by hand", "today", "operator", (0, 1), "nobody", ("records agree",),
        "Agree with the site how units done by a person are marked. They are not the robot's.", "Do not accuse anybody: they are helping.",
        remote=True, alike=("two feeds count the same unit twice",)),
    "wont_finish": _kind(
        "Tonight's work will not be finished in time", "now", "operator", (1800, 2), "nobody", ("looked after",),
        "Tell the site now, while they can still move some of it to people. Say how many are left.", remote=True,
        alike=("the list grew during the shift", "it was slow only for an hour")),
    "food_held": _kind(
        "Food has been standing too long", "now", "floor", (0, 1), "look", ("looked after",),
        "The site's own food rules decide. Mark it, put it aside, and ask whoever runs the kitchen.", release="person"),
    "messages_not_arriving": _kind(
        "Station's messages are not getting through", "today", "operator", (300, 2), "nobody", ("person answered",),
        "Use the second way of reaching each person, and test the first one again.", remote=True),
    "ai_spending": _kind(
        "The robot's AI costs far more than usual", "today", "operator", (3600, 2), "nobody", ("cause written down",),
        "Is it retrying without end, or has the price or the model changed?", remote=True),
    "agent_wrong": _kind(
        "The agent's picture answers were wrong", "today", "operator", (0, 1), "nobody", ("cause written down", "bad case", "records agree"),
        "Go through its answers since the last one a person agreed with. Then try the bad case again.", hold=True, remote=True, release="person",
        alike=("the camera moved", "the goods changed", "the pictures were taken too early")),
    "private_data": _kind(
        "Something private was caught or sent", "today", "operator", (0, 1), "nobody", ("cause written down", "looked after"),
        "Stop that camera or that export, say what was in it and who has it, and tell the site's manager.", remote=True, release="person"),
    "other": _kind(
        "Something else is wrong", "now", "operator", (0, 1), "look", ("cause written down",),
        "Say what you see, since when, and whether anybody is near it.", release="person"),

    # ---- power, network and Station's own health
    "power_cut": _kind(
        "The power went", "now", "facility", (0, 1), "reset", ("robot answers", "fresh picture", "arm check", "rehearsal"),
        "Is it the whole building or only this circuit? When it is back, the operator starts the cell again, in the maker's order.", STOPPED,
        hold=True, release="person"),
    "station_was_off": _kind(
        "This computer was off or asleep", "today", "operator", (0, 1), "nobody", ("fresh picture", "robot answers"),
        "Set it never to sleep, and to start by itself after a power cut.", hold=True, remote=True,
        alike=("a power cut", "an update that restarted it", "somebody closed the lid")),
    "no_internet": _kind(
        "This computer cannot reach the internet", "today", "facility", (600, 3), "plug", ("back online",),
        "Station goes on recording here. Nobody far away can be told until it is back, so look at the router and the cable.",
        alike=("only one service is down", "the site blocks it", "a login page appeared")),
    "source_broken": _kind(
        "A record Station reads has stopped or is damaged", "today", "operator", (300, 3), "nobody", ("source reads",),
        "Open the program that writes it. Nothing is lost if the robot kept its own log.", hold=False, remote=True,
        alike=("the file was moved or renamed", "a program update changed its format", "the disk is full")),
    "records_stale": _kind(
        "The site's own record has not come", "today", "orders", (3600, 2), "nobody", ("source reads",),
        "Ask whoever owns the orders for today's export.", remote=True, alike=("nothing was ordered today", "the export runs only at night")),
    "records_disagree": _kind(
        "The site's record and Station's answers do not agree", "today", "operator", (0, 1), "nobody", ("records agree",),
        "Go through the listed units one by one with the site.", hold=False, remote=True, release="person",
        alike=("a clock is wrong", "somebody finished units by hand", "one order in two boxes")),
    "clock_wrong": _kind(
        "Two clocks do not agree", "today", "operator", (300, 2), "nobody", ("source reads",),
        "Set the computers to take their time from the network. Work near the start and end of a shift may be on the wrong day.", hold=False, remote=True),
    "disk_low": _kind(
        "This computer is running out of space", "today", "operator", (600, 2), "nobody", ("source reads",),
        "Move old recordings to another disk. When it is full, recordings and records both stop.",
        "Do not delete recordings of work the site has not accepted yet.", remote=True),
    "agent_cannot_run": _kind(
        "The AI agent cannot run", "today", "operator", (0, 2), "nobody", ("agent answers",),
        "Is it signed in, and is its plan or key used up? The fixed rules go on watching and calling people without it.", remote=True,
        alike=("no internet", "an update signed it out")),
    "person_unreachable": _kind(
        "Nobody could be reached", "today", "operator", (0, 1), "nobody", ("person answered",),
        "Go through who is called, on which phone, and try a test alert with each of them.", remote=True),
}

# One cause, one incident. While the first is open, the others are written into it instead of waking anybody again.
COVERS = {
    "camera_review": ("camera_moved", "camera_drifting", "camera_missing", "camera_frozen", "camera_blocked", "camera_dark", "camera_blurred"),
    "power_cut": ("lights_out", "attempt_stuck", "robot_stopped", "camera_missing", "camera_dark", "camera_frozen", "robot_silent", "no_internet", "station_was_off", "source_broken", "no_work_done"),
    "no_internet": ("slow_answer", "records_stale", "agent_cannot_run"),
    "robot_silent": ("source_broken", "no_work_done", "attempt_stuck"),
    "attempt_stuck": ("no_work_done", "slower_than_usual"),
    "no_work_done": ("attempt_stuck", "slower_than_usual"),
    "failing_run": ("success_falling",),
    "lights_out": ("camera_dark", "camera_blurred", "camera_moved", "camera_blocked"),
    "robot_stopped": ("no_work_done", "attempt_stuck", "slower_than_usual", "robot_by_hand"),
    "collision": ("robot_stopped", "no_work_done", "attempt_stuck", "robot_by_hand", "camera_blocked"),
    "someone_hurt": ("person_in_area", "robot_stopped", "robot_by_hand", "no_work_done", "attempt_stuck", "camera_blocked"),
    "smoke_or_fire": ("camera_blurred", "camera_dark", "camera_blocked", "camera_missing", "robot_stopped", "robot_silent", "no_work_done"),
    "disk_low": ("source_broken", "camera_frozen"),
    "camera_moved": ("camera_review", "camera_drifting", "camera_blurred", "failing_run", "success_falling"),
    "camera_missing": ("camera_frozen", "camera_dark"),
    "out_of_supplies": ("no_work_done", "slower_than_usual", "attempt_stuck"),
    "output_full": ("no_work_done", "slower_than_usual", "attempt_stuck"),
    "jam": ("robot_stopped", "no_work_done", "attempt_stuck"),
    "changed": ("robot_silent", "robot_by_hand"),
    "bench_moved": ("camera_moved", "camera_drifting", "failing_run", "success_falling"),
    "hazard_broken": ("robot_stopped", "no_work_done", "robot_by_hand"),
    "robot_by_hand": ("no_work_done", "attempt_stuck", "slower_than_usual"),
}
# When every camera moved together it was not the cameras.
TOGETHER = {"camera_moved": "bench_moved", "camera_dark": "lights_out"}
# These are over by the time anybody hears of them. There is nothing to put right, only something to prove.
OVER_ALREADY = {"station_was_off": "This computer is on again.", "changed": "The change is made.", "job_changed": "The new rule holds from now on.",
                "restarted_by_someone": "It runs again.", "done_but_not": "That unit is made.", "wrong_count": "That unit is made."}
