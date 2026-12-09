"""Received e-Belge that could not be read (a picture in a note, a long street name, an EndpointID,
an empty name, a despatch time with a time zone, two workers reading at once) are read again from
their own XML now that the reader keeps all of these. Records that were read are not touched.
Runs again safely."""


def execute():
    from trebelge.received import read_all_again

    read_all_again()
