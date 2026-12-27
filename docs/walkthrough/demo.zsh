# Points this zsh at the demo: source docs/walkthrough/demo.zsh
# It sets the PATH, WTT_ROOT and the functions wtt and demo, for this shell only. What is not built yet is built.
typeset -g wtt_clone=${${(%):-%x}:A:h:h:h}
typeset -gU path
path=($wtt_clone/target/release $path)
export WTT_ROOT=$wtt_clone/tmp/demo/Programming

demo() { # goes to the demo from any folder. demo new makes it anew first
	builtin cd / # the folder it stands in may be a demo that is gone
	[[ -x $wtt_clone/target/release/wtt ]] || make -C $wtt_clone build || return
	[[ $1 != new && -e $wtt_clone/tmp/demo/ready ]] || sh $wtt_clone/docs/walkthrough/demo.sh || return
	builtin cd $WTT_ROOT/shop
}

demo && eval "$(command wtt shell)"
