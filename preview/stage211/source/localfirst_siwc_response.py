"""Bounded HTTPResponse reader; no transport, credential or URL authority."""

def read_bounded_response(response,peer,remaining,cap,lengths,error_type,size_message,incomplete_message):
    # HTTPConnection.getresponse() detaches a close-delimited response socket.
    # HTTPResponse.read1 closes its file at the final Content-Length byte or
    # terminal chunk. At that point the captured peer can already be invalid.
    # Never set the timeout on a closed response merely to discover EOF.
    data=bytearray()
    while not response.isclosed():
        peer.settimeout(remaining())
        block=response.read1(min(8192,cap+1-len(data)))
        remaining() # includes stale selection/stop and shared absolute budget
        if not block:break
        data.extend(block)
        if len(data)>cap:raise error_type(size_message)
    remaining() # even for zero/no body and final read
    if lengths and int(lengths[0])!=len(data):raise error_type(incomplete_message)
    return bytes(data)
