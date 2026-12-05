package Delivery {
    private import ScalarValues::*;
    private import SI::*;
    item def Go;
    item def Ext;
    item def Stop;
    item def Reset;
    item def ExtL; item def ExtR;
    item def GoL; item def GoR;
    item def StopL; item def StopR;
    item def Data { attribute value : Integer; }

    state def Boundary {
        entry; then a;
        state a; state b; state c;
        transition first a accept after 1 [s] then b;
        transition first b accept Go then c;
    }
    state def TimerChain {
        entry; then a;
        state a; state b; state c; state d;
        transition first a accept after 1 [s] then b;
        transition first b then c;
        transition first c accept after 0.5 [s] then d;
    }
    state def TimerFirst {
        entry; then a;
        state a; state b; state c; state d;
        transition first a accept after 1 [s] then b;
        transition first a accept Go then d;
        transition first b accept Go then c;
    }
    state def SignalFirst {
        entry; then a;
        state a; state b; state c; state d;
        transition first a accept Go then d;
        transition first a accept after 1 [s] then b;
        transition first b accept Go then c;
    }
    state def FalseTimerFirst {
        entry; then a;
        state a; state b; state d;
        transition first a accept after 1 [s] if false then b;
        transition first a accept Go then d;
    }
    state def FalseSignalFirst {
        entry; then a;
        state a; state b; state d;
        transition first a accept Go if false then d;
        transition first a accept after 1 [s] then b;
    }
    state def Startup {
        entry; then a;
        state a; state c;
        transition first a accept Go then c;
    }
    state def SelfExit {
        port own;
        entry; then a;
        state a { exit send new Go() to own; }
        state b; state c;
        transition first a accept Ext then b;
        transition first b accept Go then c;
    }
    state def SelfEffect {
        port own;
        entry; then a;
        state a; state b; state c;
        transition first a accept Ext do send new Go() to own then b;
        transition first b accept Go then c;
    }
    state def SelfEntry {
        port own;
        entry; then a;
        state a;
        state b { entry send new Go() to own; }
        state c;
        transition first a accept Ext then b;
        transition first b accept Go then c;
    }
    state def SelfGoFirst {
        port own;
        entry; then a;
        state a; state b; state c; state d;
        transition first a accept Ext do send new Go() to own then b;
        transition first b accept Go then c;
        transition first b accept Stop then d;
    }
    state def SelfStopFirst {
        port own;
        entry; then a;
        state a; state b; state c; state d;
        transition first a accept Ext do send new Go() to own then b;
        transition first b accept Stop then d;
        transition first b accept Go then c;
    }
    state def Payload {
        port own;
        attribute sourceValue : Integer := 42;
        attribute received : Integer := 0;
        entry; then a;
        state a;
        state b { entry assign sourceValue := 99; }
        state c; state verified; state wrong;
        transition first a accept Ext
            do send new Data(value=sourceValue) to own then b;
        transition first b accept data : Data
            do assign received := data.value then c;
        transition first c if received == 42 and sourceValue == 99 then verified;
        transition first c then wrong;
    }
    state def Reentry {
        entry; then a;
        state a; state d;
        transition first a accept Reset then a;
        transition first a accept Go then d;
    }
    state def TimerReplacement {
        entry; then a;
        state a; state b;
        transition first a accept Reset then a;
        transition first a accept after 1 [s] then b;
    }
    state def Declined {
        attribute ready : Boolean := false;
        entry; then a;
        state a; state b;
        transition first a accept Go if ready then b;
    }
    state def Nested {
        entry; then p;
        state p {
            entry; then a;
            state a; state b; state c;
            transition first a accept after 1 [s] then b;
            transition first b accept Go then c;
        }
    }
    state def Parallel {
        entry; then p;
        state p parallel {
            state left {
                entry; then a;
                state a; state b; state c;
                transition first a accept after 1 [s] then b;
                transition first b accept Go then c;
            }
            state right {
                entry; then a;
                state a; state b; state c;
                transition first a accept after 1 [s] then b;
                transition first b accept Go then c;
            }
        }
    }
    state def ParallelGuard {
        attribute ready : Boolean := false;
        entry; then p;
        state p parallel {
            state left {
                entry; then a;
                state a; state b;
                transition first a accept after 1 [s]
                    do assign ready := true then b;
            }
            state right {
                entry; then a;
                state a; state b;
                transition first a accept after 1 [s] if ready then b;
            }
        }
    }
    state def ParallelSend {
        port own;
        entry; then p;
        state p parallel {
            state left {
                entry; then a;
                state a; state b; state c; state d;
                transition first a accept ExtL do send new GoL() to own then b;
                transition first b accept GoL then c;
                transition first b accept StopL then d;
            }
            state right {
                entry; then a;
                state a; state b; state c; state d;
                transition first a accept ExtR do send new GoR() to own then b;
                transition first b accept GoR then c;
                transition first b accept StopR then d;
            }
        }
    }
    state def NestedEntrySends {
        port own;
        entry; then a;
        state a;
        state p {
            entry send new Go() to own;
            then c;
            state c { entry send new Stop() to own; }
            state d; state e;
            transition first c accept Stop then d;
            transition first c accept Go then e;
        }
        transition first a accept Ext then p;
    }
    state def NestedSameSignal {
        port own;
        entry; then a;
        state a;
        state p {
            entry send new Go() to own;
            then c;
            state c { entry send new Go() to own; }
            state e;
            transition first c accept Go then e;
        }
        transition first a accept Ext then p;
    }
    state def SharedEventRegions {
        port own;
        entry; then p;
        state p parallel {
            state left {
                entry; then a;
                state a; state b; state c; state d;
                transition first a accept Ext do send new Go() to own then b;
                transition first b accept Go then c;
                transition first b accept Stop then d;
            }
            state right {
                entry; then a;
                state a; state b; state c; state d;
                transition first a accept Ext do send new GoR() to own then b;
                transition first b accept GoR then c;
                transition first b accept Stop then d;
            }
        }
    }
}
