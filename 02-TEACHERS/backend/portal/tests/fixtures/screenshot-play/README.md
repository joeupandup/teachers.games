# Made-up games for the start-the-game check

Small games in the shapes teachers' uploads take, written for `scripts/verify_screenshot_play.py`. Each draws a
magenta square in its top-left corner only while it is being played, so a picture of play can be told from a
picture of its menu. `form-start` starts through a form: since D101 the site's player lets a game hear its own Submit
buttons. `form-posts-away` does the same without stopping its form, which points at another site, so its picture shows
play only if the player's `form-action 'none'` keeps the form from sending anything. (In the site's real player,
Chrome and Edge then empty the frame, because the play page allows no other site in its frame; Firefox and Safari
keep the game playing. Nothing is sent in any of them.) `class-code` needs a code only
the teacher knows, so it is expected to stay on its menu and get no picture. `leaves-page` leaves for another site
after 1.6 seconds of play: its picture must be one taken before it left.
