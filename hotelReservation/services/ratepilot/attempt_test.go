package ratepilot

import (
	"context"
	"testing"

	"github.com/google/uuid"
	"github.com/opentracing/opentracing-go"
	"github.com/uber/jaeger-client-go"
	"google.golang.org/grpc/metadata"
)

func TestCorrelation(t *testing.T) {
	tracer, closer := jaeger.NewTracer("test", jaeger.NewConstSampler(true), jaeger.NewNullReporter())
	defer closer.Close()
	span := tracer.StartSpan("hotels")
	defer span.Finish()
	ctx := opentracing.ContextWithSpan(context.Background(), span)
	receive := func(out context.Context) context.Context {
		md, _ := metadata.FromOutgoingContext(out)
		return metadata.NewIncomingContext(ctx, md)
	}
	front := FromHTTP(ctx, []string{"test-123"})
	if front.RequestID != "test-123" || front.TraceID != span.Context().(jaeger.SpanContext).TraceID().String() {
		t.Fatal(front)
	}
	search := FromRPC(receive(front.Forward(ctx)))
	for n := 1; n <= 2; n++ {
		a := Attempt{Correlation: search, LogicalID: "same", ID: uuid.NewString(), Number: n}
		got := Incoming(receive(a.Outgoing(ctx)))
		if got != a || got.Correlation != front {
			t.Fatal(got)
		}
	}
	for _, values := range [][]string{nil, {"bad id"}, {"one", "two"}} {
		if _, err := uuid.Parse(FromHTTP(context.Background(), values).RequestID); err != nil {
			t.Fatal(err)
		}
	}
}
