# The shell of a workflow whose steps print what strangers wrote (a ticket page, an event's title): a step's script, run
# as GitHub's own default shell runs it, with GitHub's workflow commands turned off for all it prints. A line such as
# ::add-mask:: or ##[error] in a page's text would else hide words of the log, or say what the run did not. The word
# that would turn them on again is new each time and printed once, before anything a page says.
#
#     defaults: { run: { shell: 'bash .github/plain.sh {0}' } }
echo "::stop-commands::$(cat /proc/sys/kernel/random/uuid)"
exec bash -e "$1"
