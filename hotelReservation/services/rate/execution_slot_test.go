package rate

import (
	"context"
	"errors"
	"reflect"
	"testing"

	pb "github.com/delimitrou/DeathStarBench/tree/master/hotelReservation/services/rate/proto"
)

type observation struct {
	id, event string
	occupied  int
}

func TestExecutionSlot(t *testing.T) {
	for _, tc := range []struct {
		name string
		err  error
	}{{"success", nil}, {"error", errors.New("handler error")}} {
		t.Run(tc.name, func(t *testing.T) {
			var events []observation
			slot := executionSlot{record: func(id, event string, n int) { events = append(events, observation{id, event, n}) }}
			result := new(pb.Result)
			got, err := slot.run(context.Background(), nil, func(context.Context, *pb.Request) (*pb.Result, error) {
				if slot.released == nil {
					t.Fatal("handler ran without admission")
				}
				return result, tc.err
			})
			if got != result || err != tc.err || slot.released != nil {
				t.Fatalf("result=%v error=%v slot=%v", got, err, slot.released)
			}
			if len(events) != 3 {
				t.Fatal(events)
			}
			id := events[0].id
			if id == "" || !reflect.DeepEqual(events, []observation{{id, "arrival", 0}, {id, "admission", 1}, {id, "release", 0}}) {
				t.Fatal(events)
			}
		})
	}
}

func TestGetRatesCancelWhileWaiting(t *testing.T) {
	events := make(chan observation, 8)
	slot := &executionSlot{record: func(id, event string, n int) { events <- observation{id, event, n} }}
	finish := make(chan struct{})
	done := make(chan struct{})
	go func() {
		defer close(done)
		slot.run(context.Background(), nil, func(context.Context, *pb.Request) (*pb.Result, error) { <-finish; return nil, nil })
	}()
	holder := <-events
	admitted := <-events
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	waiter := make(chan error, 1)
	go func() { _, err := (&Server{pilot: slot}).GetRates(ctx, nil); waiter <- err }()
	arrival := <-events
	cancel()
	if err := <-waiter; err != context.Canceled {
		t.Fatal(err)
	}
	canceled := <-events
	close(finish)
	<-done
	release := <-events
	if holder.id == arrival.id || holder.event != "arrival" || holder.occupied != 0 || admitted != (observation{holder.id, "admission", 1}) || arrival.event != "arrival" || arrival.occupied != 1 || canceled != (observation{arrival.id, "canceled", 1}) || release != (observation{holder.id, "release", 0}) || len(events) != 0 {
		t.Fatal(holder, admitted, arrival, canceled, release)
	}
}
