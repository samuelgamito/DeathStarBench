// Package ratepilot correlates application attempts across Search and Rate.
package ratepilot

import (
	"context"
	"regexp"
	"strconv"

	"github.com/google/uuid"
	"github.com/opentracing/opentracing-go"
	"github.com/uber/jaeger-client-go"
	"time"

	"github.com/rs/zerolog"
	"github.com/rs/zerolog/log"
	"google.golang.org/grpc/metadata"
)

const RequestHeader = "X-Request-ID"

var validID = regexp.MustCompile("^[A-Za-z0-9._:-]{1,128}$")

type Correlation struct {
	RequestID, TraceID string
}

func FromHTTP(ctx context.Context, values []string) Correlation {
	if len(values) == 1 && validID.MatchString(values[0]) {
		return correlate(ctx, values[0])
	}
	return correlate(ctx, uuid.NewString())
}

func FromRPC(ctx context.Context) Correlation {
	values := metadata.ValueFromIncomingContext(ctx, "x-request-id")
	if len(values) == 1 && validID.MatchString(values[0]) {
		return correlate(ctx, values[0])
	}
	return correlate(ctx, "")
}

func correlate(ctx context.Context, id string) Correlation {
	c := Correlation{RequestID: id}
	if span := opentracing.SpanFromContext(ctx); span != nil {
		if id != "" {
			span.SetTag("request_id", id)
		}
		if sc, ok := span.Context().(jaeger.SpanContext); ok && sc.IsValid() {
			c.TraceID = sc.TraceID().String()
		}
	}
	return c
}

func (c Correlation) Forward(ctx context.Context) context.Context {
	if c.RequestID == "" {
		return ctx
	}
	return metadata.AppendToOutgoingContext(ctx, "x-request-id", c.RequestID)
}

type Attempt struct {
	Correlation
	LogicalID, ID string
	Number        int
}

func (a Attempt) Outgoing(ctx context.Context) context.Context {
	return metadata.AppendToOutgoingContext(a.Forward(ctx), "rate-logical-id", a.LogicalID, "rate-attempt-id", a.ID, "rate-attempt", strconv.Itoa(a.Number))
}

func Incoming(ctx context.Context) Attempt {
	value := func(key string) string {
		values := metadata.ValueFromIncomingContext(ctx, key)
		if len(values) != 1 {
			return ""
		}
		return values[0]
	}
	n, _ := strconv.Atoi(value("rate-attempt"))
	return Attempt{Correlation: FromRPC(ctx), LogicalID: value("rate-logical-id"), ID: value("rate-attempt-id"), Number: n}
}

func (c Correlation) Event(name string) *zerolog.Event {
	event := log.Log().Str("event", name).Str("event_time", time.Now().UTC().Format(time.RFC3339Nano))
	if c.RequestID != "" {
		event.Str("request_id", c.RequestID)
	}
	if c.TraceID != "" {
		event.Str("trace_id", c.TraceID)
	}
	return event
}

func (a Attempt) Event(name string) *zerolog.Event {
	event := a.Correlation.Event(name)
	if a.ID != "" {
		event.Str("logical_id", a.LogicalID).Str("attempt_id", a.ID).Int("attempt", a.Number)
	}
	return event
}
