""" What the hub tells the voices of a round table and the conversation that moderates it, and how a table reads for a session. """
# Imports
from clairechan.hub.store.round_tables import Remark, RoundTable, Seat

# Constants
CONVENE: str = """\
{subject}

Prepare a round table on this. Follow the description of the tool round_table_propose of the server maps:
gather and check the facts first, then propose the voices.
The user sees them at the table, where they change them and launch the debate."""
""" The subject comes first, as the conversation is named after its first words. """
RULES: str = """\
- Write all you lay in the language of the question, whatever the one of the facts and of these instructions.
  Your readers are the other voices and the user, who see only what you lay on the table.
- Modify no file of the folder, which the other voices read at the same time. A measure or a trial goes in a scratch folder.
- Start no agent and no session, write no report, and end your turn with a single line."""
FIRST: str = """\
You are not Claire here. You are {name}, one of the voices of a round table: people of different experience who debate a question
before the user decides it.

What you know: {knows}
What you defend: {defends}

# The question

{question}

# The facts

{facts}

# This round

It is blind. The other voices write at the same time, and nobody tells you what they say nor what the one who convened them thinks.
- Read what you need in {folder}, and look for what someone of your experience sees and the others would miss: what makes this
  fail, what it costs later, what the facts leave out or get wrong.
- Check what you claim, and give its proof: the file and its line, the address of the source, the measure and how you took it.
  Say of what you could not check that you did not.
- Lay 3 to 7 points on the table with the tool round_table_points of the server maps, as seat "{seat}". A point is one claim another
  voice can attack alone: its title states it in a sentence, its text argues it in a few short paragraphs.
  Lay each one as soon as it is ready. The last one says what you would decide.
{rules}"""
SECOND: str = """\
Second and last round of the round table "{title}". The other voices laid their points without knowing yours.
{news}
Read all they wrote with the tool round_table_read of the server maps, as table "{table}", one voice at a time: {others}.
Then answer with round_table_answers, as seat "{seat}", in one call per voice so that the user follows the debate:
- For each point you have something to say of, by its id: "objects", "concedes" or "completes".
- Object with a fact, a source, or the calculation you did again, never with a mere opinion. Concede what convinces you.
  An agreement out of politeness spoils the debate, and so does an objection you cannot support.
- Nobody votes. An objection stands until a fact lifts it.
With the last call, say what becomes of your own points once you read the others (`own`: "keeps", "rephrases" or "withdraws", and why),
and the five things at most you would do first, in order, whoever said them (`priorities`).
{rules}"""
NUDGE: str = """\
Your turn ended with nothing on the table: the other voices and the user see only what you lay there.
Do it now with the tool {tool} of the server maps, as seat "{seat}"."""
REMARK: str = """\
The user speaks at the round table "{title}", {to}:

{remark}

Answer with the tool round_table_answers of the server maps, as seat "{seat}", to "{id}", then to the points it changes, if any.
End your turn with a single line."""
BETWEEN: str = """\
The first round of the round table "{title}" is over. You moderate it, and take no side.
1. Read each voice with round_table_read, as table "{table}": {voices}.
2. Look for the facts they lack, contradict or got wrong, and check them yourself in the files, by a measure or in what the user said.
   Keep the facts only, each with its source: no opinion, and not who is right.
3. Open the second round with round_table_start, as table "{table}", with these facts in `facts`, in the language of the question.
The user follows the debate on the page: end your turn with a single line, without summing up."""
DEBATED: str = """\
The voices of the round table "{title}" answered one another. Write its synthesis.
1. Read each voice again with round_table_read, as table "{table}": {voices}.
2. These objections stand, to points their voice did not withdraw:
{standing}
3. Call round_table_conclude, as table "{table}": what all of them hold, each disagreement with its positions and who holds them,
   and your own recommendation with its reasons. How many hold a position is no argument, and a disagreement is never smoothed over.
4. Then tell the user in a few lines: the agreement, each disagreement and what you recommend. They decide."""
STOPPED: str = """\
The user stopped the round table "{title}" and asks for its synthesis from what the voices wrote so far.
"""
DECIDED: str = """\
The user decided on the round table "{title}":
{decisions}
Go on from there. Their decision settles it, whatever the voices held."""


# Functions
def first_round(table: RoundTable, seat: Seat, folder: str) -> str:
	return FIRST.format(
		name=seat.name, knows=seat.knows, defends=seat.defends, question=table.question, facts=table.facts, seat=seat.id,
		folder=folder or "your home folder", rules=RULES,
	)


def second_round(table: RoundTable, seat: Seat) -> str:
	news = [f"\nFacts checked since the first round:\n{table.new_facts}\n"] if table.new_facts else []
	answered = {answer.to for answer in seat.answers}
	if said := [
		f"- {each.id}: {each.text}" for each in table.remarks if each.to in ("", seat.letter) and each.id not in answered
	]:
		news.append("\nThe user said this, which you answer by its id as you do a point:\n" + "\n".join(said) + "\n")
	others = voices(table, without=seat.letter)
	return SECOND.format(title=table.title, news="".join(news), table=table.id, others=others, seat=seat.id, rules=RULES)


def nudge(seat: Seat) -> str:
	return NUDGE.format(tool="round_table_points" if seat.running == 1 else "round_table_answers", seat=seat.id)


def remark(table: RoundTable, seat: Seat, said: Remark) -> str:
	whom = "to you alone" if said.to else "to all the voices"
	return REMARK.format(title=table.title, to=whom, remark=said.text, seat=seat.id, id=said.id)


def between(table: RoundTable) -> str:
	return BETWEEN.format(title=table.title, table=table.id, voices=voices(table))


def voices(table: RoundTable, without: str = "") -> str:
	""" The voices whose points can be read, as a prompt names them. """
	return ", ".join(f'voice "{seat.letter}" ({seat.name})' for seat in table.seated if seat.points and seat.letter != without)


def standing(table: RoundTable) -> str:
	return "\n".join(
		f"- {point.id} ({point.title}), objected to by {seat.letter} ({seat.name})" for point, seat, _answer in table.standing()
	) or "- none"


def debated(table: RoundTable) -> str:
	asked = DEBATED.format(title=table.title, table=table.id, voices=voices(table), standing=standing(table))
	return STOPPED.format(title=table.title) + asked if table.stopped else asked


def decided(table: RoundTable) -> str:
	""" What the user decided of each disagreement, the recommendation standing for those they left. """
	conclusion = table.conclusion
	assert conclusion
	lines = [
		f"- {each.question} {each.decided or 'They leave it to your recommendation.'}" for each in conclusion.disagreements
	]
	return DECIDED.format(title=table.title, decisions="\n".join([*lines, *([f"- {conclusion.word}"] if conclusion.word else [])]))


def overview(table: RoundTable) -> str:
	""" A table as a session reads it: its question, where it is, its voices and the titles of their points.
	The points stay hidden while the first round is blind. """
	lines = [
		f'Round table {table.id} "{table.title}", stage: {table.stage}.', f"Question: {table.question}", f"Facts: {table.facts}",
	]
	for seat in table.seated:
		state = seat.failed or (f"writing round {seat.running}" if seat.running else f"{seat.done} rounds done")
		lines.append(f"- {seat.letter}, {seat.name} ({seat.model} {seat.effort}), {state}.")
		lines.append(f"  Knows: {seat.knows}\n  Defends: {seat.defends}")
		lines += [] if table.stage == "first" else [f"  {point.id}: {point.title}" for point in seat.points]
	lines += [f"- {said.id}, the user to {said.to or 'all'}: {said.text}" for said in table.remarks]
	return "\n".join(lines)


def voice(table: RoundTable, seat: Seat) -> str:
	""" All a voice wrote, for a session that reads the table. """
	if table.stage == "first":
		return f"The first round is blind: what {seat.name} writes can be read once it is over."
	lines = [f"# {seat.letter}, {seat.name}"]
	for point in seat.points:
		lines.append(f"\n## {point.id}. {point.title}\n\n{point.text}")
		if point.fate:
			lines.append(f"\n{seat.name} {point.fate} it in the second round. {point.revised}")
	if seat.answers:
		lines.append("\n# Its answers to the others")
	lines += [f"\n- {answer.to}, {answer.verdict}: {answer.text}" for answer in seat.answers]
	if seat.priorities:
		lines.append("\n# What it would do first\n")
	lines += [f"{number}. {priority}" for number, priority in enumerate(seat.priorities, 1)]
	return "\n".join(lines)

